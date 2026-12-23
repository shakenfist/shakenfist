# Copyright 2019 Michael Still and contributors
"""The two test_agentops.py files are one implementation, checked here.

Issue 4318: ``test_interface_plug_and_exec_reboot`` (and its dhcp
sibling) existed as near-identical copies in
``smoke_ci_tests/test_agentops.py`` and
``guest_ci_tests/test_agentops.py``, and the copies drifted -- fixes
landed in the smoke copy and never reached the guest copy, which runs in
the merge queue. The fix hoisted the smoke implementation into
``shakenfist_ci/instance_hotplug.py``, following the mixin pattern
``docs/developer_guide/coding_rules.md`` documents with
``database_tier.DatabaseTierTestsMixin`` as the worked example.

Issue 5244 is the rest of those same two files: the six agent operation
tests they also both carried, which had drifted in both directions by
the time anybody counted. They are now
``agent_operations.AgentOperationTestsMixin``, so both mixins are
checked here together.

This file is the guard against re-drift: it fails if either suite class
stops inheriting either mixin, or grows a local method which shadows one
of the shared tests -- which is exactly what a well-meaning "fix the
test in the suite that failed" edit would do. The functional suites
cannot check this themselves because each only ever imports its own
copy.

The suite modules import ``shakenfist_client``, which is not installed
in the unit test environment, so they are imported here behind the same
stubs ``test_ci_capacity_wait.py`` uses to load ``shakenfist_ci.base``.
"""

import logging
import os
import sys
import types

from shakenfist.tests import base as test_base


CI_SUITE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    'deploy', 'shakenfist_ci')


def _client_stubs():
    """A shakenfist_client which is only its exception taxonomy.

    ``base.py`` builds ``AGENT_OPERATION_FAILURES`` at import time from
    these exception classes, and the suite modules assert against them,
    so the stub defines the taxonomy and nothing else.
    """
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

    apiclient.ASYNC_PAUSE = 'pause'
    apiclient.ASYNC_CONTINUE = 'continue'
    apiclient.Client = type(
        'Client', (), {'__init__': lambda self, *a, **kw: None})

    client.apiclient = apiclient
    return client, apiclient


def _load_suite_modules():
    """Import both mixins and both suites' test_agentops behind stubs.

    Everything mutated here is put back, because stestr runs the whole
    unit suite in one process and a stubbed shakenfist_client left in
    sys.modules would be a trap for a later test rather than a
    convenience for this one.
    """
    stub_names = ('prettytable', 'shakenfist_client',
                  'shakenfist_client.apiclient', 'shakenfist_ci',
                  'shakenfist_ci.agent_operations', 'shakenfist_ci.base',
                  'shakenfist_ci.instance_hotplug',
                  'shakenfist_ci.process', 'shakenfist_ci.retries',
                  'shakenfist_ci.smoke_ci_tests',
                  'shakenfist_ci.smoke_ci_tests.test_agentops',
                  'shakenfist_ci.guest_ci_tests',
                  'shakenfist_ci.guest_ci_tests.test_agentops')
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

        import shakenfist_ci.agent_operations as agent_operations
        import shakenfist_ci.guest_ci_tests.test_agentops as guest_agentops
        import shakenfist_ci.instance_hotplug as instance_hotplug
        import shakenfist_ci.smoke_ci_tests.test_agentops as smoke_agentops
        return (agent_operations, instance_hotplug, smoke_agentops,
                guest_agentops)

    finally:
        sys.path[:] = saved_path
        for name, module in saved_modules.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
        root_logger.handlers[:] = saved_handlers
        root_logger.setLevel(saved_level)


(agent_operations, instance_hotplug, smoke_agentops,
 guest_agentops) = _load_suite_modules()


# Each shared mixin, and the tests it owns. A test added to a mixin
# belongs here too, which is the point at which both suites are held to
# running that one copy of it.
SHARED_MIXINS = (
    (instance_hotplug.InstanceHotplugTestsMixin,
     ('test_interface_plug_address_in_use_is_refused_without_harm',
      'test_interface_plug_and_exec_dhcp',
      'test_interface_plug_and_exec_reboot'),
     4318),
    (agent_operations.AgentOperationTestsMixin,
     ('test_get',
      'test_get_missing_file',
      'test_instance_execute_large',
      'test_instance_execute_small',
      'test_instance_put_and_get_blob',
      'test_put_and_exec_large_stdout'),
     5244),
)

# The one agent operation test which is deliberately not shared: it is a
# server-behaviour test, so it runs in the suite which runs on every
# pull request and nowhere else.
SMOKE_ONLY_TESTS = ('test_instance_view_lists_queued_agent_operations',)


class AgentopsSuiteSharingTestCase(test_base.ShakenFistTestCase):
    def test_mixins_define_the_shared_tests(self):
        for mixin, names, issue in SHARED_MIXINS:
            for name in names:
                self.assertIn(
                    name, vars(mixin),
                    f'{name} is missing from {mixin.__name__} '
                    f'(issue {issue})')

    def test_both_suites_mix_in_the_shared_implementations(self):
        for module in (smoke_agentops, guest_agentops):
            for mixin, _, issue in SHARED_MIXINS:
                self.assertIn(
                    mixin, module.TestAgentOperations.__mro__,
                    f'{module.__name__}.TestAgentOperations does not inherit '
                    f'{mixin.__name__} (issue {issue})')

    def test_neither_suite_shadows_a_shared_test(self):
        # A local method with one of these names is how the pre-4318 and
        # pre-5244 duplication would silently come back: the suite would
        # run its own copy and the shared one would look covered in
        # review.
        for module in (smoke_agentops, guest_agentops):
            for mixin, names, issue in SHARED_MIXINS:
                for name in names:
                    self.assertNotIn(
                        name, vars(module.TestAgentOperations),
                        f'{module.__name__}.TestAgentOperations defines a '
                        f'local {name}, shadowing the shared implementation '
                        f'on {mixin.__name__} (issue {issue})')
                    self.assertIs(
                        getattr(module.TestAgentOperations, name),
                        getattr(mixin, name),
                        f'{module.__name__}.TestAgentOperations.{name} is '
                        f'not the {mixin.__name__} implementation')

    def test_the_suites_define_only_what_is_theirs(self):
        # Everything either suite class defines itself, beyond the
        # smoke-only tests above and __init__. A test which belongs to
        # both suites and is written into one of them is the defect this
        # file exists to catch, and it is cheaper to catch by what a
        # suite defines than by name.
        for module, allowed in ((smoke_agentops, SMOKE_ONLY_TESTS),
                                (guest_agentops, ())):
            local = tuple(sorted(
                name for name in vars(module.TestAgentOperations)
                if name.startswith('test_')))
            self.assertEqual(
                tuple(sorted(allowed)), local,
                f'{module.__name__}.TestAgentOperations defines tests which '
                'are not in its allowed local set. A test both suites '
                'should run belongs on a mixin in shakenfist_ci/, not in a '
                'suite directory (issues 4318 and 5244); a test which is '
                'genuinely for one suite only belongs in this list, with a '
                'comment saying why.')

    def test_the_shared_setup_is_not_duplicated(self):
        # The network the agent operation tests share is allocated by
        # the mixin's setUp(). A suite which also defines setUp() has
        # either replaced that or allocated the network twice, and both
        # copies of this file had a setUp() to begin with.
        self.assertIn(
            'setUp', vars(agent_operations.AgentOperationTestsMixin),
            'AgentOperationTestsMixin no longer allocates the network its '
            'tests share')
        for module in (smoke_agentops, guest_agentops):
            self.assertNotIn(
                'setUp', vars(module.TestAgentOperations),
                f'{module.__name__}.TestAgentOperations defines its own '
                'setUp, which is the duplication issue 5244 removed')
