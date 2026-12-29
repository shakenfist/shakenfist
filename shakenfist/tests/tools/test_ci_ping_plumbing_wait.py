# Copyright 2026 Michael Still and contributors
"""A ping the network node cannot send yet is a wait, not a failure.

``NetworkPingEndpoint.get`` answers a retryable 503 when the node the
request was redirected to has no namespace for the network (#5472). The
namespace is plumbed asynchronously by that node's own worker, so a ping
issued just after a create -- or just after the network node role moved
-- can legitimately be refused for as long as the plumbing takes, and
``BaseTestCase._test_ping()`` rides that out rather than reporting it as
a dropped packet.

The distinction this file is about is between the two things a 503 could
mean to the suite. Ridden out it is a slow network node; reported as
packet loss it is an assertion about connectivity which the ping never
measured, because no ICMP left the host. Both ends are pinned: the retry
is exercised with a stubbed clock, and the deadline arm fails with the
server's own body rather than with ``None`` packet loss, which is what
reading the statistics line out of an error body would have produced.

``base.py`` is loaded by path with stubs because the functional suite
imports ``shakenfist_client`` and ``prettytable``, neither of which is a
test dependency of this repository -- the same loader
``test_ci_capacity_wait.py`` documents. Only the clock is substituted
inside it: ``retries.retry_while_transient()`` binds its clock and sleep
as default arguments, so a test which wants the loop to run more than
once without sleeping has to hand them in.
"""

import importlib.util
import logging
import os
import sys
import types

from unittest import mock

from shakenfist.tests import base as test_base


CI_SUITE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    'deploy', 'shakenfist_ci')


def _client_stubs():
    """A shakenfist_client which is only what base.py reads at import."""
    client = types.ModuleType('shakenfist_client')
    apiclient = types.ModuleType('shakenfist_client.apiclient')

    class APIException(Exception):
        def __init__(self, message='', method=None, url=None,
                     status_code=None, text=None):
            super().__init__(message)
            self.status_code = status_code
            self.text = text

    apiclient.APIException = APIException
    for name in ('InsufficientResourcesException',
                 'ResourceStateConflictException',
                 'ResourceNotFoundException',
                 'RequestMalformedException',
                 'ServiceUnavailableException',
                 'IncapableException',
                 'AgentCommandError',
                 'AgentOperationFailed',
                 'AgentAwaitTimeout'):
        setattr(apiclient, name, type(name, (APIException,), {}))

    apiclient.TimeoutException = type('TimeoutException', (Exception,), {})
    apiclient.ASYNC_PAUSE = 'pause'
    apiclient.Client = type(
        'Client', (), {'__init__': lambda self, *a, **kw: None})

    client.apiclient = apiclient
    return client, apiclient


def _load_ci_base():
    stub_names = ('prettytable', 'shakenfist_client',
                  'shakenfist_client.apiclient', 'shakenfist_ci',
                  'shakenfist_ci.base', 'shakenfist_ci.process',
                  'shakenfist_ci.retries')
    saved_path = list(sys.path)
    saved_modules = {name: sys.modules.get(name) for name in stub_names}
    root_logger = logging.getLogger()
    saved_handlers = list(root_logger.handlers)
    saved_level = root_logger.level

    try:
        sys.path.insert(0, os.path.dirname(CI_SUITE))
        for name in stub_names:
            sys.modules.pop(name, None)

        prettytable = types.ModuleType('prettytable')
        prettytable.PrettyTable = type('PrettyTable', (), {})
        sys.modules['prettytable'] = prettytable

        client, apiclient = _client_stubs()
        sys.modules['shakenfist_client'] = client
        sys.modules['shakenfist_client.apiclient'] = apiclient

        import shakenfist_ci.base as ci_base
        return ci_base, apiclient

    finally:
        sys.path[:] = saved_path
        for name, module in saved_modules.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
        root_logger.handlers[:] = saved_handlers
        root_logger.setLevel(saved_level)


ci_base, ci_apiclient = _load_ci_base()


def _retries_on_a_stub_clock(ci_retries, sleeps):
    """``ci_base.retries`` with the loop's clock and sleep handed in.

    Sleeping advances the clock, so a test which stubs the sleep still
    reaches the deadline rather than looping for ever.
    """
    now = [1000.0]

    def _sleep(seconds):
        sleeps.append(seconds)
        now[0] += seconds

    shim = types.ModuleType('shakenfist_ci_retries_shim')

    def retry_while_transient(request, transient_statuses, deadline,
                              interval=10, **kwargs):
        return ci_retries.retry_while_transient(
            request, transient_statuses, deadline, clock=lambda: now[0],
            sleep=_sleep, interval=interval)

    shim.retry_while_transient = retry_while_transient
    shim.now = now
    return shim


CLEAN_PING = {
    'stdout': [
        'PING 10.0.0.5 (10.0.0.5) 56(84) bytes of data.',
        '',
        '--- 10.0.0.5 ping statistics ---',
        '10 packets transmitted, 10 received, 0% packet loss, time 9213ms'
    ],
    'stderr': ['']
}


class PingPlumbingWaitTestCase(test_base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()

        self.sleeps = []
        self.shim = _retries_on_a_stub_clock(ci_base.retries, self.sleeps)
        patcher = mock.patch.object(ci_base, 'retries', self.shim)
        patcher.start()
        self.addCleanup(patcher.stop)

        # time.time() is only read to build the deadline, and the stub
        # clock starts at the same place, so the deadline this produces
        # is NETWORK_PLUMBING_WAIT ahead of the loop's first reading.
        time_patcher = mock.patch.object(ci_base.time, 'time',
                                         lambda: self.shim.now[0])
        time_patcher.start()
        self.addCleanup(time_patcher.stop)

        self.case = object.__new__(ci_base.BaseTestCase)
        self.case.system_client = mock.MagicMock()
        self.case._emit_tracing_event = mock.MagicMock()
        self.case._log_netns = mock.MagicMock()
        self.case._log_console = mock.MagicMock()
        self.case._log_guest_diagnostics = mock.MagicMock()
        self.case._log_instance_events = mock.MagicMock()

    def _unavailable(self):
        return ci_apiclient.APIException(
            'ping unavailable', status_code=503,
            text='{"error": "the network is not plumbed on the network node '
                 'which handled this request, please retry"}')

    def test_a_ping_refused_while_plumbing_is_retried(self):
        self.case.system_client.ping.side_effect = [
            self._unavailable(), self._unavailable(), CLEAN_PING]

        self.case._test_ping('inst', 'net', '10.0.0.5', True)

        self.assertEqual(3, self.case.system_client.ping.call_count)
        self.assertEqual([5, 5], self.sleeps)

    def test_a_ping_never_plumbed_fails_with_the_servers_answer(self):
        def _always_unavailable(*args, **kwargs):
            raise self._unavailable()

        self.case.system_client.ping.side_effect = _always_unavailable

        e = self.assertRaises(
            self.case.failureException, self.case._test_ping,
            'inst', 'net', '10.0.0.5', True)

        # The namespace, not the packets: a test which read packet loss
        # out of this body would report "expected True != actual None"
        # and send the reader looking at the guest.
        self.assertIn('no namespace', str(e))
        self.assertIn('not plumbed', str(e))
        self.case._log_netns.assert_called_once_with()

        # And it waited the whole budget before saying so. At least,
        # because the loop checks the deadline after the request rather
        # than before the sleep, so the last interval overshoots it.
        self.assertGreaterEqual(
            sum(self.sleeps), ci_base.NETWORK_PLUMBING_WAIT)
        self.assertLess(
            sum(self.sleeps), ci_base.NETWORK_PLUMBING_WAIT + 10)

    def test_a_refusal_which_is_not_a_503_still_raises(self):
        # A 404 for a network which does not exist is the test's own
        # answer, and waiting it out would report it at the deadline as
        # if the cluster had been slow.
        self.case.system_client.ping.side_effect = \
            ci_apiclient.ResourceNotFoundException(
                'network not found', status_code=404, text='{}')

        self.assertRaises(
            ci_apiclient.ResourceNotFoundException, self.case._test_ping,
            'inst', 'net', '10.0.0.5', True)
        self.assertEqual([], self.sleeps)
