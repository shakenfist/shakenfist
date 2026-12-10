from shakenfist_ci import agent_operations
from shakenfist_ci import base
from shakenfist_ci import instance_hotplug


class TestAgentOperations(agent_operations.AgentOperationTestsMixin,
                          instance_hotplug.InstanceHotplugTestsMixin,
                          base.BaseNamespacedTestCase):
    # Every test in this class is defined on one of the two mixins, so the
    # smoke and guest suites run one implementation of each: the interface
    # hot plug tests (issue 4318) and the agent operation tests (issue
    # 5244). Do not add a local copy of either here -- a local method with
    # a shared test's name shadows the shared one, which is how the
    # duplication both issues fixed would come back. The network the agent
    # operation tests use is allocated by the mixin's setUp(), which is why
    # this class has none.
    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'agentops'
        super().__init__(*args, **kwargs)
