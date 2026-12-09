"""Functional coverage of the agent operation timing budgets.

The sidechannel daemon used to give every agent operation a hardcoded 900
second backstop. It now has two budgets a caller can set per operation: a
wall-clock deadline, and a progress timeout which only applies to commands
which can actually report progress (see
docs/plans/PLAN-agent-operation-deadlines.md). Until this suite existed,
nothing in functional CI exercised either of them.

Every assertion here is about a state, or about the presence and rough
magnitude of an absolute timestamp. None of them is about how many seconds
something took. CI hardware is contended and shared, so a test which asserts
that an operation expired "within ten seconds" is a flake written on
purpose.

The retry and attempt-bound tests were added by issue #4077. Both stand on the same controlled stall: a get-file of
a FIFO wedges the agent's blocking open() in the guest kernel (the issue
#3516 wedge shape), which stalls an attempt deterministically without this
suite ever asserting an elapsed duration.
"""

import json
import time

from testtools import content

from shakenfist_ci import base
from shakenfist_client import apiclient


# Mirrors of the two server side defaults, which live in
# shakenfist/config.py as AGENT_OPERATION_DEFAULT_DEADLINE (:240) and
# AGENT_OPERATION_DEFAULT_PROGRESS_TIMEOUT (:259). Neither is published
# through the REST API, so the suite cannot read them from the cluster it is
# talking to. If either default is retuned, this pair moves with it.
AGENT_OPERATION_DEFAULT_DEADLINE = 600
AGENT_OPERATION_DEFAULT_PROGRESS_TIMEOUT = 30

# Mirror of AGENT_OPERATION_MAX_DEADLINE, the operator ceiling on both
# timing parameters (issue #4074), for the same cannot-read-it-from-the-
# cluster reason as the pair above.
AGENT_OPERATION_MAX_DEADLINE = 86400

# Mirror of AGENT_OPERATION_MAX_ATTEMPTS (shakenfist/config.py), again
# because nothing publishes it. The exhaustion test asserts equality
# against this, so a retuned cap fails that test until this moves too --
# which is the mirror working, not the mirror being a maintenance trap.
AGENT_OPERATION_MAX_ATTEMPTS = 3

# The progress timeout handed to the operations below which are meant to
# stall. Half the server default, because the exhaustion test pays for
# AGENT_OPERATION_MAX_ATTEMPTS of these back to back on every pull
# request. Not lower than that: the window has to comfortably cover the
# agent answering a stat before it wedges, or a slow guest expires an
# attempt that was about to stall properly anyway and the assertion
# about *which* attempt saw what gets murky.
STALL_PROGRESS_TIMEOUT_SECONDS = 15

# What the rescuer in the retry test writes over the stall target's
# path once the first attempt has provably wedged on it. Deliberately
# free of spaces and shell metacharacters, because it travels as a
# printf argument inside an already-quoted guest command line.
RETRY_RESCUE_CONTENT = 'rescued-after-a-stall'

# How long the rescuer holds the FIFO's write end open after the first
# get-file attempt attaches to it. It only has to outlive that
# attempt's progress timeout: close it earlier and the wedged read
# returns EOF, which *completes* the transfer as an empty file instead
# of stalling it, and the retry this test exists to observe never
# happens. Six times what is strictly needed, in the same insurance
# spirit as BLOCKER_SECONDS.
RETRY_RESCUE_HOLD_SECONDS = 120

# How far a freshly created operation's deadline may sit from where this
# test's own clock says it should. The deadline is an absolute timestamp
# stamped by whichever API node answered the request, so this window is
# tolerance for clock skew between that node and the node running the suite,
# plus however long the request spent on the wire. It is not a statement
# about how precise the deadline is. Two minutes is far more skew than an
# NTP synchronised cluster ever shows, and is still narrow enough that no
# default at all, or the 900 second backstop this replaced, fails here.
DEADLINE_CLOCK_SKEW_ALLOWANCE = 120

# How long the blocking operation in the two queue tests occupies the
# instance's single executor slot. It only has to outlast the deadline on
# the operation queued behind it, which passes five seconds after that
# operation is created, so this is six times what is strictly needed --
# cheap insurance in a suite that runs on every pull request, where the
# alternative is a test that occasionally proves nothing.
BLOCKER_SECONDS = 30

# The deadline given to the operation which is expected to expire. Small
# enough that it has certainly passed by the time the executor slot frees,
# and deliberately not zero: deadline_seconds=0 means "no wall-clock
# deadline at all" to the API, not "expire immediately".
SHORT_DEADLINE_SECONDS = 5

# How long the silent command in the progress timeout test produces no
# output for. Twice the default progress window, so a run which passes
# cannot be explained by scheduling jitter around the boundary, and no
# longer than that because the whole cost is paid on every pull request.
NO_PROGRESS_SECONDS = 2 * AGENT_OPERATION_DEFAULT_PROGRESS_TIMEOUT

# An absolute bound on every wait below. These exist only to turn a hung
# test into a diagnosable failure -- an operation which expires in ten
# seconds and one which expires in two minutes are both a pass -- so they
# are deliberately generous, in the same spirit as base.py's
# AGENT_OPERATION_TIMEOUT.
AGENTOP_STATE_TIMEOUT = 300


class TestAgentOperationDeadlines(base.BaseNamespacedTestCase):
    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'aopdeadlines'
        super().__init__(*args, **kwargs)

    def setUp(self):
        super().setUp()

        # The client only sends deadline_seconds and
        # progress_timeout_seconds to a server which advertises this
        # capability (_add_agentop_timing() in client-python's apiclient).
        # Against a server which does not, it silently sends neither and
        # every operation below quietly gets the server default instead of
        # the deadline it asked for -- which would make the expiry tests
        # pass or fail for reasons that have nothing to do with what they
        # claim to cover. Fail loudly here instead of subtly there.
        self.assertTrue(
            self.test_client.check_capability('agentoperation-deadlines'),
            'The API server does not advertise the agentoperation-deadlines '
            'capability, so the client will not send the timing parameters '
            'these tests are about.')

        # Creating an agent operation through self.test_client blocks.
        # instance_execute(), instance_put_blob() and instance_get() all end
        # in the client's _await_agentop(), which polls until the async
        # strategy's deadline -- 60 seconds for the ASYNC_PAUSE client the
        # base class builds -- and, worse for these tests, raises
        # AgentOperationFailed the instant it polls a terminal failure
        # state. An operation which is *expected* to expire would therefore
        # arrive as an exception out of the create call rather than as
        # something to inspect. An ASYNC_CONTINUE client returns the
        # operation exactly as the POST response described it and never
        # polls, which is what these tests want: they do their own waiting,
        # explicitly and with a bound. The alternative -- catching
        # AgentOperationFailed and reading e.op_view -- would work, but it
        # makes an assertion about the operation contingent on an exception
        # having been raised, which is a worse thing to have to read.
        self.nonblocking_client = apiclient.Client(
            base_url=self.system_client.base_url,
            namespace=self.namespace, key=self.namespace_key,
            async_strategy=apiclient.ASYNC_CONTINUE)

        self.net_one = self.test_client.allocate_network(
            '192.168.243.0/24', True, True, '%s-net-one' % self.namespace,
            provide_dns=True)
        self.addDetail(
            'net_one',
            content.text_content(json.dumps(self.net_one, indent=4,
                                            sort_keys=True)))
        self._await_networks_ready([self.net_one['uuid']])

    def _create_ready_instance(self, name):
        inst = self.create_instance(
            name, 1, 1024,
            [
                {
                    'network_uuid': self.net_one['uuid']
                }
            ],
            [
                {
                    'size': 8,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'disk'
                }
            ], None, None)
        self.addDetail(
            'inst',
            content.text_content(json.dumps(inst, indent=4, sort_keys=True)))

        # Wait for the instance agent to report in
        self._await_instance_ready(inst['uuid'])
        return inst

    def test_queued_operation_expires_on_its_deadline(self):
        inst = self._create_ready_instance('test-aop-deadline-queued')

        # The sidechannel dispatcher runs at most one executor per instance
        # and skips an instance which already has a live one, so this
        # operation holds the instance's only executor slot for the whole
        # sleep and anything enqueued behind it waits. It takes the server
        # default deadline, which is twenty times longer than it needs.
        blocker = self.nonblocking_client.instance_execute(
            inst['uuid'], f'sleep {BLOCKER_SECONDS}')

        # This one cannot possibly run until the blocker finishes, by which
        # time its own deadline has long passed.
        # Instance.agent_operation_next() is what notices: it is the
        # dequeue enforcement point, and it expires and retires a queued
        # head whose wall-clock deadline has passed rather than handing it
        # to the executor.
        victim = self.nonblocking_client.instance_execute(
            inst['uuid'], 'whoami', deadline_seconds=SHORT_DEADLINE_SECONDS)

        victim = self._await_agentop_state(
            inst['uuid'], victim, ('expired',), AGENTOP_STATE_TIMEOUT,
            'the operation expected to expire while queued')

        # It never executed. attempts is incremented by the executor at the
        # moment it moves an operation to executing (record_attempt(), from
        # SideChannelExecutorJob's socket loop), so a zero here is the
        # assertion that this operation expired without ever occupying the
        # executor -- which is the entire point of enforcing the deadline at
        # dequeue rather than only inside the executor.
        self.assertEqual(
            0, victim['attempts'],
            f'Expired operation was dispatched to an executor anyway: {victim}')
        self.assertEqual(
            {}, victim['results'],
            f'Expired operation produced results: {victim}')

        # Which budget ran out is an enumerated fact on the external
        # view (issue 4075), so a client can branch on it without
        # parsing the audit event's prose. This one was the wall clock.
        self.assertEqual(
            'deadline', victim['expiry_reason'],
            f'Expired operation does not name the budget that expired '
            f'it: {victim}')

        # Leave the instance idle for the namespace teardown rather than
        # racing it against a live agent operation. The blocker has
        # necessarily already finished -- the expiry above cannot happen
        # until it does -- so this returns on its first poll.
        self._await_agentop_complete(
            inst['uuid'], blocker, AGENTOP_STATE_TIMEOUT,
            f'sleep {BLOCKER_SECONDS}')

    def test_default_deadline_is_published(self):
        inst = self._create_ready_instance('test-aop-deadline-default')

        # No deadline_seconds, so the API server applies
        # AGENT_OPERATION_DEFAULT_DEADLINE at request receipt and stores it
        # as an absolute timestamp. The bracket is read around the call
        # because the request itself takes time, and the deadline is
        # stamped somewhere in the middle of it.
        before = time.time()
        aop = self.nonblocking_client.instance_execute(inst['uuid'], 'whoami')
        after = time.time()

        self.assertIsNotNone(
            aop.get('deadline'),
            f'Agent operation created with no deadline_seconds has no '
            f'deadline: {aop}')

        earliest = (before + AGENT_OPERATION_DEFAULT_DEADLINE
                    - DEADLINE_CLOCK_SKEW_ALLOWANCE)
        latest = (after + AGENT_OPERATION_DEFAULT_DEADLINE
                  + DEADLINE_CLOCK_SKEW_ALLOWANCE)
        self.assertTrue(
            earliest <= aop['deadline'] <= latest,
            f'Agent operation deadline {aop["deadline"]} is not roughly '
            f'{AGENT_OPERATION_DEFAULT_DEADLINE} seconds from now: expected '
            f'between {earliest} and {latest}. The operation was: {aop}')

        # A deadline above the operator ceiling is refused with a 400
        # before anything is created (issue #4074). Piggybacked on this
        # test rather than given its own, because the refusal happens
        # after the agent readiness check and so needs a ready instance
        # -- and booting one for a single expected 400 would double the
        # suite's cost for no more coverage.
        self.assertRaises(
            apiclient.RequestMalformedException,
            self.nonblocking_client.instance_execute,
            inst['uuid'], 'whoami',
            deadline_seconds=AGENT_OPERATION_MAX_DEADLINE + 1)

        self._await_agentop_complete(
            inst['uuid'], aop, AGENTOP_STATE_TIMEOUT, 'whoami')

    def test_silent_execute_survives_the_progress_timeout(self):
        inst = self._create_ready_instance('test-aop-deadline-noprogress')

        aop = self.nonblocking_client.instance_execute(
            inst['uuid'], f'sleep {NO_PROGRESS_SECONDS}; echo done')

        # The execute endpoint publishes no progress_timeout_seconds and
        # records an explicit zero, because no command it builds can report
        # progress -- and the executor independently declines to apply the
        # window unless the in-flight handler says it reports progress
        # (ExecuteCommand.reports_progress is False). Asserting the stored
        # zero here means a regression which quietly started applying the
        # default to execute is reported as itself, rather than as a
        # mysterious expiry further down.
        self.assertEqual(
            0, aop['progress_timeout'],
            f'Agent execute operation was given a progress timeout: {aop}')

        aop = self._await_agentop_complete(
            inst['uuid'], aop, AGENTOP_STATE_TIMEOUT,
            f'sleep {NO_PROGRESS_SECONDS}; echo done')

        self.assertEqual(
            'done\n', aop['results']['0']['stdout'],
            f'Agent operation result "0" stdout value lacks expected value '
            f'"done\\n": {aop}')

    def test_expiry_frees_the_executor_slot(self):
        inst = self._create_ready_instance('test-aop-deadline-unblocks')

        # Same shape as test_queued_operation_expires_on_its_deadline, plus
        # a third operation behind the one which expires. The question this
        # asks is whether an expired operation is retired from its
        # instance's queue or left there as a corpse the dispatcher trips
        # over -- before the queue learned about terminal states, a head
        # which was never going to run blocked its instance forever.
        blocker = self.nonblocking_client.instance_execute(
            inst['uuid'], f'sleep {BLOCKER_SECONDS}')
        victim = self.nonblocking_client.instance_execute(
            inst['uuid'], 'whoami', deadline_seconds=SHORT_DEADLINE_SECONDS)
        follower = self.nonblocking_client.instance_execute(
            inst['uuid'], 'whoami')

        victim = self._await_agentop_state(
            inst['uuid'], victim, ('expired',), AGENTOP_STATE_TIMEOUT,
            'the operation expected to expire while queued')

        # complete is accepted alongside executing because whoami is fast
        # enough to be finished before the next poll, and a completed
        # operation is a strictly stronger demonstration that the slot
        # freed than a dispatched one.
        follower = self._await_agentop_state(
            inst['uuid'], follower, ('executing', 'complete'),
            AGENTOP_STATE_TIMEOUT, 'whoami queued behind an expired operation')
        follower = self._await_agentop_complete(
            inst['uuid'], follower, AGENTOP_STATE_TIMEOUT,
            'whoami queued behind an expired operation')

        self.assertEqual(
            'root\n', follower['results']['0']['stdout'],
            f'Agent operation result "0" stdout value lacks expected value '
            f'"root\\n": {follower}')

        self._await_agentop_complete(
            inst['uuid'], blocker, AGENTOP_STATE_TIMEOUT,
            f'sleep {BLOCKER_SECONDS}')

    def test_stalled_transfer_is_retried_to_completion(self):
        # The central behavioural claim of retry, previously only
        # covered at the unit level (issue #4077): an attempt which
        # stalls is requeued (the EXECUTING -> QUEUED edge) and a later
        # dispatch of the same operation succeeds, from the same place
        # in line.
        inst = self._create_ready_instance('test-aop-deadline-retry')

        # Arm the guest with a get-file target which wedges exactly one
        # attempt, without this test having to time anything. The
        # target starts as a FIFO, so the agent's open() blocks in the
        # guest kernel -- the issue #3516 wedge shape. That is also
        # what lets the rescuer be event-driven rather than a timer:
        # its own open of the FIFO's write end (exec 9>) blocks until a
        # reader attaches, and the only reader there will ever be is
        # the first get-file attempt. The moment that attempt attaches,
        # the rescuer replaces the path with a regular file for the
        # next attempt to find -- while holding the original FIFO's
        # write end open and silent, so the attached attempt can see
        # neither data nor EOF and provably stalls. The replacement is a
        # rename of a file prepared in advance, so the path is never
        # absent: the attached attempt is still between its open() and
        # whatever it does next by path, and an rm-then-create left a
        # window where that found nothing and errored instead of
        # stalling. The subshell's fds are all redirected because the
        # agent collects execute output with communicate(), which
        # would otherwise wait on the inherited pipes for the length of
        # the rescuer's sleep.
        target = '/tmp/sf-retry-target'
        arm = (
            f'printf {RETRY_RESCUE_CONTENT} > {target}.rescue; '
            f'mkfifo {target}; '
            f'( exec 9>{target}; mv -f {target}.rescue {target}; '
            f'sleep {RETRY_RESCUE_HOLD_SECONDS} ) >/dev/null 2>&1 </dev/null &'
        )
        armed = self.nonblocking_client.instance_execute(inst['uuid'], arm)
        self._await_agentop_complete(
            inst['uuid'], armed, AGENTOP_STATE_TIMEOUT,
            'arming the stall-then-rescue fixture')

        # No deadline_seconds, so the server default (ten minutes)
        # applies and what is being shown is that a stall well inside
        # the caller's wall-clock budget is retried rather than fatal.
        aop = self.nonblocking_client.instance_get(
            inst['uuid'], target,
            progress_timeout_seconds=STALL_PROGRESS_TIMEOUT_SECONDS)
        aop = self._await_agentop_complete(
            inst['uuid'], aop, AGENTOP_STATE_TIMEOUT,
            f'get {target} across a stalled first attempt')

        # Completing in more than one dispatch is the retry claim
        # itself. attempts is written by the executor as it moves the
        # operation to executing, so two means: dispatched, abandoned,
        # dispatched again -- and _await_agentop_complete() has already
        # asserted the second life ended in complete, not expired.
        self.assertGreaterEqual(
            aop['attempts'], 2,
            f'Operation completed on its first attempt, so the stall this '
            f'test depends on never happened: {aop}')
        self.assertLessEqual(
            aop['attempts'], AGENT_OPERATION_MAX_ATTEMPTS,
            f'Operation was dispatched more times than the attempt cap '
            f'permits: {aop}')
        self.assertIsNone(
            aop['expiry_reason'],
            f'Completed operation carries an expiry reason: {aop}')

        # And the caller gets the rescuer's file, not flotsam from the
        # wedged attempt -- requeueing clears the abandoned attempt's
        # results precisely so a caller can never read a blob from an
        # attempt which went nowhere.
        self.assertIn(
            '0', aop['results'],
            f'Completed get-file has no result at index 0: {aop}')
        content_blob = aop['results']['0'].get('content_blob')
        self.assertIsNotNone(
            content_blob,
            f'Completed get-file result names no content blob: {aop}')
        b = self.test_client.get_blob(content_blob)
        self.assertEqual(
            len(RETRY_RESCUE_CONTENT), b['size'],
            f'Fetched blob is not the rescue file: {b}')

    def test_attempt_exhaustion_reaches_a_terminal_state(self):
        # The attempt bound, previously only covered at the unit level
        # (issue #4077): an operation whose every attempt stalls is
        # dispatched AGENT_OPERATION_MAX_ATTEMPTS times and then
        # expires, rather than retrying forever or wedging in
        # executing.
        inst = self._create_ready_instance('test-aop-deadline-attempts')

        # A FIFO nothing ever writes to or rescues: every attempt's
        # open() blocks in the guest kernel and every attempt stalls.
        target = '/tmp/sf-attempts-fifo'
        armed = self.nonblocking_client.instance_execute(
            inst['uuid'], f'mkfifo {target}')
        self._await_agentop_complete(
            inst['uuid'], armed, AGENTOP_STATE_TIMEOUT, f'mkfifo {target}')

        # deadline_seconds=0 is the API's documented sentinel for no
        # wall-clock deadline at all, with the progress timeout still
        # bounding each attempt. The attempt cap is
        # therefore the only thing standing between this operation and
        # retrying forever, which is exactly what this test is about --
        # with a deadline the retry loop would eventually be cut short
        # by the wrong budget and the cap would go unexercised.
        aop = self.nonblocking_client.instance_get(
            inst['uuid'], target, deadline_seconds=0,
            progress_timeout_seconds=STALL_PROGRESS_TIMEOUT_SECONDS)

        aop = self._await_agentop_state(
            inst['uuid'], aop, ('expired',), AGENTOP_STATE_TIMEOUT,
            'the operation expected to exhaust its attempt cap')

        # Exactly the cap: the final stall found attempts at the bound
        # and expired instead of requeueing. More would mean the bound
        # leaks; fewer would mean something else ended the operation
        # and this test proved nothing about the cap.
        self.assertEqual(
            AGENT_OPERATION_MAX_ATTEMPTS, aop['attempts'],
            f'Operation did not exhaust exactly the attempt cap: {aop}')

        # A stall is an exhausted progress budget, and staying that way
        # through the terminal transition is what issue #4075's field
        # is for. The 'after N attempts' prose lives on the state
        # message and the audit event, neither of which is in the view.
        self.assertEqual(
            'progress', aop['expiry_reason'],
            f'Expired operation does not blame the progress budget: {aop}')
        self.assertEqual(
            {}, aop['results'],
            f'No attempt ever transferred anything, yet the operation has '
            f'results: {aop}')

    def test_an_executing_operation_does_not_survive_a_power_off(self):
        # An instance which is not running has no sidechannel monitor,
        # and the node-local reaper examined only instances which had
        # one, so an operation which was executing when its instance
        # stopped could be reported as executing for as long as the
        # instance existed (issue #5243). This is the end to end
        # version of that contract, and it deliberately does not say
        # which mechanism honours it: the executor's own exit path
        # resolves the ordinary case, and the reaper covers the case
        # where that path never ran. Either way the operation must not
        # still claim to be running on a machine which is not.
        #
        # Its own instance rather than a share of another test's,
        # because powering an instance off is what this test does, and
        # every other test in this file needs its instance running
        # afterwards.
        inst = self._create_ready_instance('test-aop-deadline-poweroff')

        # Long enough that it cannot finish on its own inside the
        # window below, and an execute rather than a transfer because
        # an execute is never retryable -- so there is exactly one
        # terminal outcome to wait for rather than a requeue to reason
        # about.
        aop = self.nonblocking_client.instance_execute(
            inst['uuid'], f'sleep {BLOCKER_SECONDS * 10}')
        aop = self._await_agentop_state(
            inst['uuid'], aop, ('executing',), AGENTOP_STATE_TIMEOUT,
            'the operation which is to be running when the instance stops')

        # A hard power off: Instance.power_off() calls libvirt destroy(),
        # so the guest gets no chance to reply and the command in flight
        # can never report an exit code.
        self.test_client.power_off_instance(inst['uuid'])
        self._assert_power_state(inst['uuid'], 'off', 'after power off')

        # error rather than expired, because the attempt was abandoned
        # by whatever was running it going away rather than by a budget
        # running out, and the two are deliberately distinct states.
        # expired is accepted alongside it only so that a cluster slow
        # enough for the operation's wall-clock deadline to pass first
        # reports a pass rather than a flake.
        aop = self._await_agentop_state(
            inst['uuid'], aop, ('error', 'expired'), AGENTOP_STATE_TIMEOUT,
            'the operation which was executing when its instance was '
            'powered off')
        self.assertEqual(
            {}, aop['results'],
            f'Operation abandoned by a power off produced results: {aop}')
