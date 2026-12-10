# Copyright 2019 Michael Still and contributors
import datetime
import itertools
import json
from unittest import mock

from shakenfist.tests import ansible_module_loader
from shakenfist.tests import base


# The shared loader's default apiclient stub carries the exception
# hierarchy this file raises (ResourceNotFoundException subclassing
# APIException), so no overrides are needed.
sf_instance = ansible_module_loader.load_collection_module('sf_instance')


def _raise(exception):
    # Lambdas cannot raise, and get_network's stub has to answer
    # differently per reference.
    raise exception


class SfInstanceDiskDirtinessTestCase(base.ShakenFistTestCase):
    # A minimal instance which is not dirty for any reason other than
    # (possibly) its disks. Interfaces are empty so _check_instance() never
    # calls out to the client.
    def _existing(self, disk_spec):
        return {
            'name': 'test',
            'cpus': 1,
            'memory': 1024,
            'interfaces': [],
            'disk_spec': disk_spec
        }

    def _params(self, **kwargs):
        params = {
            'name': 'test',
            'cpu': 1,
            'ram': 1024
        }
        params.update(kwargs)
        return params

    def _check(self, existing, params):
        log = []
        dirty, _, _ = sf_instance._check_instance(
            mock.MagicMock(), existing, params, log)
        return dirty, log

    def test_server_resolved_blob_uuid_is_not_dirty(self):
        # The exact signature from issue 3669: the server resolved the disk's
        # base into a blob once the image fetch completed, and the unchanged
        # request must still compare clean.
        existing = self._existing([{
            'base': 'debian:11',
            'blob_uuid': '73b4e968-7276-4b10-a03e-1258bcb930f1',
            'bus': None,
            'size': 10,
            'type': 'disk'
        }])
        dirty, log = self._check(existing, self._params(disks=['10@debian:11']))
        self.assertFalse(dirty, log)

    def test_unresolved_disk_spec_is_not_dirty(self):
        # The same request before the server resolved the base.
        existing = self._existing([{
            'base': 'debian:11',
            'bus': None,
            'size': 10,
            'type': 'disk'
        }])
        dirty, log = self._check(existing, self._params(disks=['10@debian:11']))
        self.assertFalse(dirty, log)

    def test_disk_base_is_still_stripped(self):
        existing = self._existing([{
            'base': None,
            'disk_base': None,
            'bus': None,
            'size': 10,
            'type': 'disk'
        }])
        dirty, log = self._check(existing, self._params(disks=['10']))
        self.assertFalse(dirty, log)

    def test_existing_disk_spec_is_not_mutated(self):
        # _check_instance() is called with the instance the caller fetched
        # from the API, and must not edit it in place.
        disk = {
            'base': 'debian:11',
            'blob_uuid': '73b4e968-7276-4b10-a03e-1258bcb930f1',
            'disk_base': 'blob://73b4e968-7276-4b10-a03e-1258bcb930f1',
            'bus': None,
            'size': 10,
            'type': 'disk'
        }
        existing = self._existing([disk])
        self._check(existing, self._params(disks=['10@debian:11']))
        self.assertIn('blob_uuid', disk)
        self.assertIn('disk_base', disk)

    def test_explicitly_requested_blob_uuid_is_compared(self):
        # A caller who names a blob_uuid in a diskspec does want it compared,
        # so a mismatch is still dirty.
        existing = self._existing([{
            'base': None,
            'blob_uuid': 'aaaaaaaa-0000-0000-0000-000000000000',
            'bus': None,
            'size': 10,
            'type': 'disk'
        }])
        params = self._params(diskspecs=[
            'size=10,blob_uuid=bbbbbbbb-0000-0000-0000-000000000000'])
        dirty, _ = self._check(existing, params)
        self.assertTrue(dirty)

    def test_explicitly_requested_blob_uuid_matching_is_clean(self):
        existing = self._existing([{
            'base': None,
            'blob_uuid': 'aaaaaaaa-0000-0000-0000-000000000000',
            'bus': None,
            'size': 10,
            'type': 'disk'
        }])
        params = self._params(diskspecs=[
            'size=10,blob_uuid=aaaaaaaa-0000-0000-0000-000000000000'])
        dirty, log = self._check(existing, params)
        self.assertFalse(dirty, log)

    def test_changed_disk_size_is_still_dirty(self):
        existing = self._existing([{
            'base': 'debian:11',
            'blob_uuid': '73b4e968-7276-4b10-a03e-1258bcb930f1',
            'bus': None,
            'size': 10,
            'type': 'disk'
        }])
        dirty, _ = self._check(existing, self._params(disks=['20@debian:11']))
        self.assertTrue(dirty)

    def test_extra_existing_disk_is_still_dirty(self):
        # An unmatched existing disk has no requested counterpart, so its
        # server populated keys are stripped -- and the length difference
        # must still be caught.
        existing = self._existing([
            {
                'base': 'debian:11',
                'blob_uuid': '73b4e968-7276-4b10-a03e-1258bcb930f1',
                'bus': None,
                'size': 10,
                'type': 'disk'
            },
            {
                'base': None,
                'bus': None,
                'size': 20,
                'type': 'disk'
            }
        ])
        dirty, _ = self._check(existing, self._params(disks=['10@debian:11']))
        self.assertTrue(dirty)


class SfInstanceNetworkDirtinessTestCase(base.ShakenFistTestCase):
    """The network half of the dirtiness comparison (issue 4277).

    The API accepts a network name or uuid and stores the uuid, so an
    instance created with a name was judged dirty on every later run
    and silently deleted and recreated. The module resolves the
    reference the way the server does before comparing.
    """

    NETWORK_UUID = '4d61d1f4-0c3b-4c5f-9b1a-9b3f1a4b7c21'

    def _existing(self, count=1, namespace='ns'):
        return {
            'name': 'test',
            'cpus': 1,
            'memory': 1024,
            'namespace': namespace,
            'interfaces': [{'uuid': 'iface-%d' % i} for i in range(count)],
            'disk_spec': []
        }

    def _params(self, **kwargs):
        params = {'name': 'test', 'cpu': 1, 'ram': 1024, 'namespace': 'ns'}
        params.update(kwargs)
        return params

    def _client(self, network_uuid=None, resolves=None):
        client = mock.MagicMock()
        client.get_interface.return_value = {
            'network_uuid': network_uuid or self.NETWORK_UUID,
            'macaddr': '02:00:00:aa:bb:cc',
            'ipv4': '10.0.0.5',
            'model': 'virtio',
            'floating': None
        }
        if resolves is None:
            resolves = {}
        client.get_network.side_effect = lambda ref, **kwargs: (
            resolves[ref] if ref in resolves
            else _raise(sf_instance.apiclient.ResourceNotFoundException()))
        return client

    def _check(self, client, existing, params):
        log = []
        dirty, _, _ = sf_instance._check_instance(
            client, existing, params, log)
        return dirty, log

    def test_a_network_named_in_the_request_is_not_dirty(self):
        # The signature from the issue: created with a name, compared
        # against the uuid the server stored.
        client = self._client(
            resolves={'mynet': {'uuid': self.NETWORK_UUID}})
        dirty, log = self._check(
            client, self._existing(), self._params(networks=['mynet']))

        self.assertFalse(dirty, log)
        client.get_network.assert_called_once_with('mynet', namespace='ns')

    def test_a_network_uuid_in_the_request_needs_no_lookup(self):
        client = self._client()
        dirty, log = self._check(
            client, self._existing(),
            self._params(networks=[self.NETWORK_UUID]))

        self.assertFalse(dirty, log)
        client.get_network.assert_not_called()

    def test_a_networkspec_naming_a_network_is_not_dirty(self):
        # The same asymmetry through the networkspecs spelling, which is
        # what shakenfist/actions' playbooks use.
        client = self._client(
            resolves={'mynet': {'uuid': self.NETWORK_UUID}})
        dirty, log = self._check(
            client, self._existing(),
            self._params(networkspecs=['network_uuid=mynet,address=10.0.0.5']))

        self.assertFalse(dirty, log)

    def test_a_different_network_is_still_dirty(self):
        other = '9f7c2f10-5a42-4a2e-8a0e-0c4a7c2f1d33'
        client = self._client(resolves={'othernet': {'uuid': other}})
        dirty, log = self._check(
            client, self._existing(), self._params(networks=['othernet']))

        self.assertTrue(dirty)
        self.assertIn(
            'Instance dirty: interface 0 changed network from %s to %s'
            % (self.NETWORK_UUID, other), log)

    def test_one_lookup_serves_every_interface_on_a_network(self):
        client = self._client(
            resolves={'mynet': {'uuid': self.NETWORK_UUID}})
        dirty, log = self._check(
            client, self._existing(count=2),
            self._params(networks=['mynet', 'mynet']))

        self.assertFalse(dirty, log)
        self.assertEqual(1, client.get_network.call_count)

    def test_a_network_which_does_not_exist_is_refused(self):
        # Previously this reported a difference and recreated the
        # instance, and the create then failed on the same reference.
        client = self._client()
        self.assertRaises(
            sf_instance.InstanceCreationException,
            self._check, client, self._existing(),
            self._params(networks=['nosuchnet']))

    def test_the_lookup_is_namespaceless_when_no_namespace_is_set(self):
        client = self._client(
            resolves={'mynet': {'uuid': self.NETWORK_UUID}})
        params = self._params(networks=['mynet'])
        params['namespace'] = None
        dirty, log = self._check(
            client, self._existing(namespace=None), params)

        self.assertFalse(dirty, log)
        client.get_network.assert_called_once_with('mynet')


class SfInstanceParameterDirtinessTestCase(base.ShakenFistTestCase):
    """Every parameter compares against the key the API actually reports.

    Issue 4061: the parameter was spelled secureboot and compared
    against existing['secureboot'], but the API reports secure_boot, so
    any explicit value -- including one matching the server exactly --
    was perpetually dirty and the instance was replaced on every run.
    The parameter has since been renamed to the API's name, leaving
    cpu/cpus and ram/memory as the only surviving mappings; the
    round-trip below covers the whole comparable family so a new
    mismatch cannot regress quietly.
    """

    # Every documented parameter which participates in the dirtiness
    # comparison, as (parameter name, API field name, value as passed,
    # value as the API reports it, a different value). placement is
    # deliberately absent: the API reports it as a node attribute, which
    # is the same class of defect but not this fix -- see issue 4061's
    # discussion. video is a dict, and is covered by
    # SfInstanceVideoTestCase.
    ROUND_TRIP = [
        ('ssh_key', 'ssh_key', 'ssh-rsa AAAA', 'ssh-rsa AAAA', 'ssh-rsa BBBB'),
        ('user_data', 'user_data', 'dXNlcg==', 'dXNlcg==', 'b3RoZXI='),
        ('nvram_template', 'nvram_template', 'tpl-one', 'tpl-one', 'tpl-two'),
        ('configdrive', 'configdrive', 'openstack-disk', 'openstack-disk',
         'none'),
        ('side_channels', 'side_channels', ['sf-agent'], ['sf-agent'],
         ['sf-agent2']),
        ('uefi', 'uefi', True, True, False),
        ('secure_boot', 'secure_boot', True, True, False),
    ]

    def _existing(self, **kwargs):
        existing = {
            'name': 'test',
            'cpus': 1,
            'memory': 1024,
            'interfaces': [],
            'disk_spec': []
        }
        existing.update(kwargs)
        return existing

    def _params(self, **kwargs):
        params = {
            'name': 'test',
            'cpu': 1,
            'ram': 1024
        }
        params.update(kwargs)
        return params

    def _check(self, existing, params):
        log = []
        dirty, _, instance_kwargs = sf_instance._check_instance(
            mock.MagicMock(), existing, params, log)
        return dirty, instance_kwargs, log

    def test_matching_values_are_clean(self):
        # The exact signature from issue 4061 is secure_boot=False against
        # a server reporting secure_boot=False, but every parameter in the
        # family has to round-trip: an instance which matches its request
        # must never be replaced.
        params = {}
        existing_extras = {}
        for param_name, existing_name, requested, reported, _ in \
                self.ROUND_TRIP:
            params[param_name] = requested
            existing_extras[existing_name] = reported
        dirty, _, log = self._check(
            self._existing(**existing_extras), self._params(**params))
        self.assertFalse(dirty, log)

    def test_explicit_false_booleans_match_the_server_default(self):
        # The value most callers write, and the one issue 4061 reported:
        # the server defaults both booleans to False and reports them.
        dirty, _, log = self._check(
            self._existing(uefi=False, secure_boot=False),
            self._params(uefi=False, secure_boot=False))
        self.assertFalse(dirty, log)

    def test_differing_values_are_dirty(self):
        for param_name, existing_name, _, reported, different in \
                self.ROUND_TRIP:
            dirty, _, _ = self._check(
                self._existing(**{existing_name: reported}),
                self._params(**{param_name: different}))
            self.assertTrue(dirty, '%s should be dirty' % param_name)

    def test_unset_parameters_are_not_compared(self):
        # An unset parameter means "no preference": the server value must
        # not make the instance dirty.
        existing_extras = {}
        for _, existing_name, _, reported, _ in self.ROUND_TRIP:
            existing_extras[existing_name] = reported
        dirty, _, log = self._check(
            self._existing(**existing_extras), self._params())
        self.assertFalse(dirty, log)

    def test_unset_parameters_are_not_passed(self):
        # A clean check returns no kwargs at all, so force dirtiness with
        # a cpu change: even then, unset optional parameters must not be
        # passed to create_instance(), so the server applies its default.
        dirty, instance_kwargs, _ = self._check(
            self._existing(), self._params(cpu=2))
        self.assertTrue(dirty)
        for param_name, existing_name, _, _, _ in self.ROUND_TRIP:
            self.assertNotIn(param_name, instance_kwargs)
            self.assertNotIn(existing_name, instance_kwargs)

    def test_booleans_are_passed_under_the_api_names(self):
        # The create_instance() kwarg has always been secure_boot, whatever
        # the parameter was called; renaming the parameter must not change
        # what is passed, and the old spelling must not reappear.
        _, instance_kwargs, _ = self._check(
            self._existing(), self._params(uefi=True, secure_boot=True))
        self.assertEqual(True, instance_kwargs.get('secure_boot'))
        self.assertEqual(True, instance_kwargs.get('uefi'))
        self.assertNotIn('secureboot', instance_kwargs)


class SfInstanceVideoTestCase(base.ShakenFistTestCase):
    """video is a videospec dict, sent and compared as one.

    Issue 4227: the parameter was a string, passed straight through to
    create_instance(), where the API declares a dict, so any play which
    set it was refused with "video: Not a valid mapping type". The same
    string was compared against the dict the API reports, so it was
    perpetually dirty too.
    """

    # What Ansible hands the module for video: {model: vga}, with the
    # other suboptions' defaults filled in.
    VGA = {'model': 'vga', 'memory': 16384, 'vdi': 'spice'}

    def _existing(self, **kwargs):
        existing = {
            'name': 'test',
            'cpus': 1,
            'memory': 1024,
            'interfaces': [],
            'disk_spec': []
        }
        existing.update(kwargs)
        return existing

    def _params(self, **kwargs):
        params = {
            'name': 'test',
            'cpu': 1,
            'ram': 1024
        }
        params.update(kwargs)
        return params

    def _check(self, existing, params):
        log = []
        dirty, _, instance_kwargs = sf_instance._check_instance(
            mock.MagicMock(), existing, params, log)
        return dirty, instance_kwargs, log

    def test_a_videospec_is_passed_as_a_dict(self):
        dirty, instance_kwargs, _ = self._check(
            self._existing(), self._params(video=dict(self.VGA)))
        self.assertTrue(dirty)
        self.assertEqual(self.VGA, instance_kwargs['video'])

    def test_a_matching_stored_videospec_is_clean(self):
        dirty, _, log = self._check(
            self._existing(video=dict(self.VGA)),
            self._params(video=dict(self.VGA)))
        self.assertFalse(dirty, log)

    def test_a_stored_string_memory_matches_the_integer(self):
        # sf-client's --videospec memory=16384 stores the string its
        # parser produced, and it is the same videospec.
        stored = dict(self.VGA, memory='16384')
        dirty, _, log = self._check(
            self._existing(video=stored), self._params(video=dict(self.VGA)))
        self.assertFalse(dirty, log)
        self.assertEqual('16384', stored['memory'])

    def test_a_stored_memory_int_cannot_parse_is_dirty(self):
        # A superscript two is a digit to str.isdigit() but not to int().
        stored = dict(self.VGA, memory='\u00b2')
        dirty, _, log = self._check(
            self._existing(video=stored), self._params(video=dict(self.VGA)))
        self.assertTrue(dirty)
        self.assertIn('Instance dirty: video has changed', log)

    def test_each_differing_key_is_dirty(self):
        for key, different in [('model', 'qxl'), ('memory', 65536),
                               ('vdi', 'spiceconcurrent')]:
            dirty, _, log = self._check(
                self._existing(video=dict(self.VGA)),
                self._params(video=dict(self.VGA, **{key: different})))
            self.assertTrue(dirty, '%s should be dirty' % key)
            self.assertIn('Instance dirty: video has changed', log)

    def test_a_stored_videospec_without_vdi_is_dirty(self):
        # Not normalised to spice: the console code reads a missing vdi
        # as no SPICE console at all.
        stored = {'model': 'vga', 'memory': 16384}
        dirty, _, _ = self._check(
            self._existing(video=stored), self._params(video=dict(self.VGA)))
        self.assertTrue(dirty)

    def test_unset_video_is_not_compared_or_passed(self):
        dirty, _, log = self._check(
            self._existing(video=dict(self.VGA)), self._params())
        self.assertFalse(dirty, log)

        dirty, instance_kwargs, _ = self._check(
            self._existing(video=dict(self.VGA)), self._params(cpu=2))
        self.assertTrue(dirty)
        self.assertNotIn('video', instance_kwargs)


class _SpecCaptured(Exception):
    pass


class SfInstanceVideoSpecTestCase(base.ShakenFistTestCase):
    """The video parameter's declaration matches the API's videospec.

    AnsibleModule is not importable here, so the spec run_module() hands
    it is captured and asserted rather than exercised.
    """

    def _video_spec(self):
        with mock.patch.object(sf_instance, 'AnsibleModule',
                               side_effect=_SpecCaptured) as ansible_module:
            with self.assertRaises(_SpecCaptured):
                sf_instance.run_module()
        return ansible_module.call_args.kwargs['argument_spec']['video']

    def test_video_is_a_dict_of_the_videospec_keys(self):
        from shakenfist.external_api import base as api_base

        spec = self._video_spec()
        schema = api_base.VIDEOSPEC_SCHEMA['properties']
        self.assertEqual('dict', spec['type'])
        self.assertEqual(set(schema), set(spec['options']))
        self.assertEqual('str', spec['options']['model']['type'])
        self.assertEqual('int', spec['options']['memory']['type'])
        self.assertEqual('integer', schema['memory']['type'])
        self.assertEqual(schema['vdi']['enum'],
                         spec['options']['vdi']['choices'])

    def test_the_defaults_are_the_servers(self):
        # The handler's whole default videospec, which an instance created
        # without one is given and reports.
        spec = self._video_spec()
        self.assertEqual(
            {'model': 'cirrus', 'memory': 16384, 'vdi': 'spice'},
            {key: option['default']
             for key, option in spec['options'].items()})

    def test_the_documentation_matches_the_spec(self):
        import yaml

        spec = self._video_spec()
        documented = yaml.safe_load(sf_instance.DOCUMENTATION)
        documented = documented['options']['video']
        self.assertEqual('dict', documented['type'])
        for key, option in spec['options'].items():
            for field in ('type', 'default', 'choices'):
                self.assertEqual(
                    option.get(field),
                    documented['suboptions'][key].get(field),
                    '%s.%s' % (key, field))


class SfInstanceHoldDirtinessTestCase(base.ShakenFistTestCase):
    """A hold must never take part in deciding whether to create.

    The server does not report a hold on an instance, so a comparison
    could never match and the instance would be replaced on every run.
    """

    def _existing(self):
        return {
            'name': 'test', 'cpus': 1, 'memory': 1024, 'interfaces': [],
            'disk_spec': [], 'state': 'created', 'uefi': True,
            'secure_boot': False, 'ssh_key': 'ssh-rsa AAAA',
            'side_channels': ['sf-agent'], 'metadata': {'a': 'b'},
        }

    def _params(self, **kwargs):
        params = {
            'name': 'test', 'cpu': 1, 'ram': 1024, 'uefi': True,
            'secure_boot': False, 'ssh_key': 'ssh-rsa AAAA',
            'side_channels': ['sf-agent'], 'metadata': {'a': 'b'}}
        params.update(kwargs)
        return params

    def _check(self, existing, params, client=None):
        log = []
        dirty, args, kwargs = sf_instance._check_instance(
            client or mock.MagicMock(), existing, params, log)
        return dirty, args, kwargs, log

    def test_the_baseline_is_clean(self):
        dirty, _, _, log = self._check(self._existing(), self._params())
        self.assertFalse(dirty, log)

    def test_setting_a_hold_does_not_make_a_matching_instance_dirty(self):
        dirty, args, kwargs, log = self._check(
            self._existing(), self._params(hold='hold-uuid'))
        self.assertFalse(dirty, log)
        self.assertIsNone(kwargs)
        self.assertEqual([], [x for x in log if 'hold' in x])

    def test_a_hold_is_carried_when_the_instance_is_dirty(self):
        existing = self._existing()
        existing['cpus'] = 2
        client = mock.MagicMock()
        client.create_instance = mock.create_autospec(
            lambda *args, hold=None, **kwargs: None)
        dirty, _, kwargs, _ = self._check(
            existing, self._params(hold='hold-uuid'), client)
        self.assertTrue(dirty)
        self.assertEqual('hold-uuid', kwargs['hold'])

    def test_an_old_client_does_not_stop_a_play_which_makes_no_create(self):
        client = mock.MagicMock()
        client.create_instance = mock.create_autospec(
            lambda *args, **kwargs: None)
        dirty, _, _, log = self._check(
            self._existing(), self._params(hold='hold-uuid'), client)
        self.assertFalse(dirty, log)

    def test_hold_detection(self):
        client = mock.MagicMock()
        client.create_instance = mock.create_autospec(
            lambda *args, hold=None, **kwargs: None)
        self.assertTrue(sf_instance._create_accepts_hold(client))
        client.create_instance = mock.create_autospec(
            lambda *args, **kwargs: None)
        self.assertFalse(sf_instance._create_accepts_hold(client))


class SfInstanceEmptyStringDirtinessTestCase(base.ShakenFistTestCase):
    """An explicit empty ssh_key or user_data means "none", like the server.

    Issue 4276: the server does not distinguish "no user data" from an
    explicit empty string -- both are stored the same way and reported
    back as null. The module compared the caller's "" against that null,
    so an instance created with user_data: "" was perpetually dirty and
    silently replaced on every run. ssh_key has the same shape.
    """

    def _existing(self, **kwargs):
        existing = {
            'name': 'test',
            'cpus': 1,
            'memory': 1024,
            'interfaces': [],
            'disk_spec': []
        }
        existing.update(kwargs)
        return existing

    def _params(self, **kwargs):
        params = {
            'name': 'test',
            'cpu': 1,
            'ram': 1024
        }
        params.update(kwargs)
        return params

    def _check(self, existing, params):
        log = []
        dirty, instance_args, _ = sf_instance._check_instance(
            mock.MagicMock(), existing, params, log)
        return dirty, instance_args, log

    def test_empty_strings_against_stored_null_are_clean(self):
        # The exact signature from issue 4276: the caller wrote "" and
        # the server reports null for both fields.
        dirty, _, log = self._check(
            self._existing(ssh_key=None, user_data=None),
            self._params(ssh_key='', user_data=''))
        self.assertFalse(dirty, log)

    def test_empty_strings_against_stored_empty_strings_are_clean(self):
        # Defensive symmetry: a server which reported '' rather than null
        # must compare clean too.
        dirty, _, log = self._check(
            self._existing(ssh_key='', user_data=''),
            self._params(ssh_key='', user_data=''))
        self.assertFalse(dirty, log)

    def test_unset_against_stored_empty_strings_is_clean(self):
        dirty, _, log = self._check(
            self._existing(ssh_key='', user_data=''), self._params())
        self.assertFalse(dirty, log)

    def test_empty_strings_are_passed_as_none(self):
        # The server treats '' and None identically on create, so the
        # normalised spelling is what gets passed. Force dirtiness with a
        # cpu change to observe the args of a create that would happen.
        # ssh_key and user_data are positional: (name, cpus, memory,
        # networks, disks, ssh_key, user_data).
        dirty, instance_args, _ = self._check(
            self._existing(), self._params(cpu=2, ssh_key='', user_data=''))
        self.assertTrue(dirty)
        self.assertIsNone(instance_args[5])
        self.assertIsNone(instance_args[6])

    def test_real_values_against_stored_null_are_still_dirty(self):
        dirty, _, _ = self._check(
            self._existing(ssh_key=None, user_data=None),
            self._params(ssh_key='ssh-rsa AAAA', user_data='dXNlcg=='))
        self.assertTrue(dirty)

    def test_real_values_are_still_passed(self):
        dirty, instance_args, _ = self._check(
            self._existing(ssh_key=None, user_data=None),
            self._params(ssh_key='ssh-rsa AAAA', user_data='dXNlcg=='))
        self.assertTrue(dirty)
        self.assertEqual('ssh-rsa AAAA', instance_args[5])
        self.assertEqual('dXNlcg==', instance_args[6])


class SfInstanceAdoptableStateTestCase(base.ShakenFistTestCase):
    """A record which will never run is dirty, however well it compares.

    Issue 4814: _check_instance() compared every field of the requested
    specification and never the existing instance's state, so state:
    present against a name whose only record was in state error -- which
    is where the server parks a refused create, and where it stays until
    somebody deletes it -- exited changed: false. The play then carried
    on against an instance which would never boot, and nothing replaced
    it.
    """

    def _existing(self, state):
        existing = {
            'name': 'test',
            'cpus': 1,
            'memory': 1024,
            'interfaces': [],
            'disk_spec': [
                {'base': 'cirros', 'bus': None, 'size': 8, 'type': 'disk'}
            ],
        }
        if state is not None:
            existing['state'] = state
        return existing

    def _check(self, existing):
        log = []
        dirty, _, _ = sf_instance._check_instance(
            mock.MagicMock(), existing,
            {'name': 'test', 'cpu': 1, 'ram': 1024, 'disks': ['8@cirros']},
            log)
        return dirty, log

    def test_an_instance_on_its_way_up_or_up_is_clean(self):
        # The states the module already names as unplaced and placed are
        # exactly the states an instance may be adopted in, so a matching
        # specification is still idempotent in every one of them.
        for state in sf_instance.UNPLACED_STATES + sf_instance.PLACED_STATES:
            dirty, log = self._check(self._existing(state))
            self.assertFalse(dirty, '%s: %s' % (state, log))

    def test_an_errored_instance_is_dirty(self):
        # The terminal state and every -error transition state: all of
        # them mean the instance will never run, and none of them clears
        # without a delete.
        for state in ['error', 'initial-error', 'preflight-error',
                      'creating-error', 'created-error',
                      'delete-wait-error']:
            dirty, log = self._check(self._existing(state))
            self.assertTrue(dirty, '%s: %s' % (state, log))

    def test_an_instance_on_its_way_out_is_dirty(self):
        # delete-wait is a lookup-by-name state too, and a record found
        # by uuid can be deleted outright. Neither is something a play
        # can use.
        for state in ['delete-wait', 'deleted']:
            dirty, log = self._check(self._existing(state))
            self.assertTrue(dirty, '%s: %s' % (state, log))

    def test_a_state_the_module_does_not_know_is_dirty(self):
        # A state this module has never heard of is not one it can
        # promise the play an instance can run from.
        dirty, _ = self._check(self._existing('hibernated'))
        self.assertTrue(dirty)

    def test_the_reason_names_the_state(self):
        # The log is the only record of why an instance was replaced, and
        # "the specification matched but the instance was dead" is not a
        # conclusion an operator can reach from the other lines.
        _dirty, log = self._check(self._existing('error'))
        self.assertIn('Instance dirty: state error is not a state an '
                      'existing instance can be adopted in', log)

    def test_an_instance_read_back_without_a_state_is_adopted(self):
        # Replacement deletes an instance. A read which did not say what
        # state the instance was in is not evidence that it is dead, and
        # failing that way would delete a live instance over a missing
        # field rather than over a real difference.
        dirty, log = self._check(self._existing(None))
        self.assertFalse(dirty, log)

    def test_a_missing_instance_is_dirty_without_a_state_reason(self):
        # Nothing exists, so the state says nothing: this is dirty
        # because the name does not match, as it always was.
        dirty, log = self._check({})
        self.assertTrue(dirty)
        self.assertEqual([], [line for line in log
                              if line.startswith('Instance dirty: state')])


# The outcome exceptions the stubbed exit_json()/fail_json() raise. They
# live in the shared loader, which documents why they are ordinary
# exceptions rather than the SystemExit the real AnsibleModule raises:
# issue 4815, where a mismatched outcome escaped assertRaises() and the
# test runner with it.
_Succeeded = ansible_module_loader.ModuleExited
_Failed = ansible_module_loader.ModuleFailed


class SfInstanceCreateBudgetTestCase(base.ShakenFistTestCase):
    """await_timeout is the budget for the whole create, not one leg.

    shakenfist/kerbside#355: the client is built with ASYNC_BLOCK, so
    create_instance waited an hour for the instance to leave 'creating'
    and then returned it still transitional. Only then did the 600 second
    await start, on the same condition. The task took the sum, about 4200
    seconds, and reported the 600 -- which is why three occurrences all
    landed within twelve seconds of each other.
    """

    PARAMS = {
        'name': 'test', 'uuid': None, 'cpu': 1, 'ram': 1024,
        'disks': ['8@cirros'], 'diskspecs': None, 'networks': None,
        'networkspecs': None, 'ssh_key': None, 'user_data': None,
        'placement': None, 'video': None, 'nvram_template': None,
        'configdrive': None, 'side_channels': None, 'uefi': None,
        'secure_boot': None, 'metadata': None, 'state': 'present',
        'api_url': 'http://localhost:13000', 'namespace': 'ns',
        'key': 'notreallyakey',
    }

    def _run(self, *args, **kwargs):
        _module, client = self._run_module_and_client(*args, **kwargs)
        return client

    def _run_module(self, *args, **kwargs):
        module, _client = self._run_module_and_client(*args, **kwargs)
        return module

    def _run_module_and_client(self, await_instance,
                               client_takes_timeout=True, create_seconds=0,
                               existing=None, await_raises=None,
                               expect_failure=False, hold=None,
                               client_takes_hold=True, create_raises=None):
        params = dict(self.PARAMS)
        params['await'] = await_instance
        if hold:
            params['hold'] = hold
        params['await_timeout'] = 600

        module = mock.MagicMock()
        module.params = params
        module.check_mode = False
        # The real AnsibleModule.exit_json terminates the module; a bare
        # MagicMock would let execution fall through into the deletion
        # path below it. Distinct exception types rather than one shared
        # outcome, because assertRaises() against a single type cannot
        # tell a success from an early bail-out, and a test whose body is
        # two negative assertions would then pass without running any of
        # the code it names.
        module.exit_json.side_effect = _Succeeded
        module.fail_json.side_effect = _Failed

        created = {'uuid': 'notreallyauuid', 'state': 'creating'}

        # An explicit pair rather than an open ended counter: the module
        # reads the clock exactly twice on this path (once before the
        # create, once before the await), so a third read from anywhere
        # fails loudly instead of quietly shifting the elapsed time.
        clock = iter([0, create_seconds])

        # The signature is the thing under test on the compatibility
        # path, so build create_instance from a real function rather than
        # a bare mock, whose signature is always (*args, **kwargs).
        def _create(*args, **kwargs):
            if create_raises:
                raise create_raises
            return created

        if client_takes_timeout and client_takes_hold:
            def create_instance(*args, timeout=None, hold=None, **kwargs):
                return _create(*args, **kwargs)
        elif client_takes_timeout:
            def create_instance(*args, timeout=None, **kwargs):
                return _create(*args, **kwargs)
        elif client_takes_hold:
            def create_instance(*args, hold=None, **kwargs):
                return _create(*args, **kwargs)
        else:
            def create_instance(*args, **kwargs):
                return _create(*args, **kwargs)

        client = mock.MagicMock()
        # create_autospec rather than a spec'd MagicMock: only the former
        # keeps a signature inspect.signature() can read, which is the
        # thing _create_accepts_timeout() looks at.
        client.create_instance = mock.create_autospec(
            create_instance, side_effect=create_instance)
        if existing is None:
            # Absent to begin with, so the module takes the create path;
            # every later lookup (the exit_json payload) finds it.
            first = sf_instance.apiclient.ResourceNotFoundException()
        else:
            first = existing
        client.get_instance.side_effect = [first] + [created] * 8
        if await_raises:
            client.await_instance_create.side_effect = await_raises

        with mock.patch.object(
                sf_instance, 'AnsibleModule', return_value=module), \
                mock.patch.object(
                    sf_instance, 'make_client', return_value=client), \
                mock.patch.object(
                    sf_instance.time, 'monotonic',
                    side_effect=lambda: next(clock)):
            self.assertRaises(
                _Failed if expect_failure else _Succeeded,
                sf_instance.run_module)

        return module, client

    def test_awaiting_makes_the_create_return_immediately(self):
        client = self._run(await_instance=True)

        _args, kwargs = client.create_instance.call_args
        self.assertEqual(0, kwargs.get('timeout'))

        # The create returns straight away, so the whole budget is left
        # for the await -- which is the point: the task now fails at
        # await_timeout rather than at 3600 + await_timeout.
        _args, kwargs = client.await_instance_create.call_args
        self.assertEqual(600, kwargs['timeout'])

    def test_a_hold_reaches_create_instance_as_a_keyword(self):
        client = self._run(await_instance=False, hold='hold-uuid')

        args, kwargs = client.create_instance.call_args
        self.assertEqual('hold-uuid', kwargs.get('hold'))
        self.assertNotIn('hold-uuid', args)

    def test_no_hold_passes_no_keyword(self):
        client = self._run(await_instance=False)

        _args, kwargs = client.create_instance.call_args
        self.assertNotIn('hold', kwargs)

    def test_a_hold_is_passed_again_when_an_instance_is_replaced(self):
        # The replacement create is made from the same kwargs as a first
        # create, and deleting an instance returns its hold unconsumed.
        existing = {
            'uuid': 'old', 'name': 'test', 'cpus': 2, 'memory': 1024,
            'state': 'created', 'interfaces': [], 'disk_spec': [],
            'namespace': 'ns'}
        with mock.patch.object(
                sf_instance, '_delete_and_wait',
                return_value={'state': 'deleted'}):
            client = self._run(
                await_instance=False, hold='hold-uuid', existing=existing)

        _args, kwargs = client.create_instance.call_args
        self.assertEqual('hold-uuid', kwargs.get('hold'))

    def test_a_client_without_hold_fails_clearly(self):
        module = self._run_module(
            await_instance=False, hold='hold-uuid', client_takes_hold=False,
            expect_failure=True)

        msg = module.fail_json.call_args.kwargs['msg']
        self.assertIn('does not support naming a hold', msg)
        self.assertIn('Upgrade shakenfist-client', msg)

    def test_a_server_without_the_capability_fails_clearly(self):
        module, client = self._run_module_and_client(
            await_instance=False, hold='hold-uuid', expect_failure=True,
            create_raises=sf_instance.apiclient.IncapableException(
                'Server lacks claim-shape-holds'))

        msg = module.fail_json.call_args.kwargs['msg']
        self.assertIn('creating an instance from a hold', msg)
        self.assertIn('Server lacks claim-shape-holds', msg)
        self.assertEqual(1, client.create_instance.call_count)

    def test_an_incapable_create_without_a_hold_does_not_blame_holds(self):
        # A create which named no hold cannot have been refused for
        # claim-shape-holds, so the message names what the exception does.
        module, _client = self._run_module_and_client(
            await_instance=False, expect_failure=True,
            create_raises=sf_instance.apiclient.IncapableException(
                'Server lacks some-other-capability'))

        msg = module.fail_json.call_args.kwargs['msg']
        self.assertNotIn('claim-shape-holds', msg)
        self.assertNotIn('hold', msg)
        self.assertIn('Server lacks some-other-capability', msg)

    def test_not_awaiting_leaves_the_create_blocking(self):
        # Without an await the create is the only thing that can wait, so
        # the historical behaviour has to survive.
        client = self._run(await_instance=False)

        _args, kwargs = client.create_instance.call_args
        self.assertNotIn('timeout', kwargs)
        client.await_instance_create.assert_not_called()

    def test_an_older_client_is_not_handed_the_new_argument(self):
        # The collection requires shakenfist-client unpinned, so the
        # control node may predate the timeout argument. Passing it there
        # is a TypeError that stops every instance creation.
        client = self._run(await_instance=True, client_takes_timeout=False)

        _args, kwargs = client.create_instance.call_args
        self.assertNotIn('timeout', kwargs)

    def test_time_spent_creating_comes_out_of_the_await_budget(self):
        # The fallback for an older client: it cannot get the task down to
        # await_timeout, but the two waits stop being added together.
        client = self._run(await_instance=True, client_takes_timeout=False,
                           create_seconds=100)

        _args, kwargs = client.await_instance_create.call_args
        self.assertEqual(500, kwargs['timeout'])

    def test_the_budget_never_goes_negative(self):
        client = self._run(await_instance=True, client_takes_timeout=False,
                           create_seconds=3600)

        _args, kwargs = client.await_instance_create.call_args
        self.assertEqual(0, kwargs['timeout'])

    def test_an_exhausted_budget_names_the_real_cause(self):
        # The client's own message would report a zero second timeout,
        # which is the symptom of the budget having gone rather than an
        # explanation of where it went -- and an unhelpful message is
        # what kerbside#355 was reported as in the first place.
        module = self._run_module(
            await_instance=True, client_takes_timeout=False,
            create_seconds=3600, await_raises=Exception('not created'),
            expect_failure=True)

        msg = module.fail_json.call_args[1]['msg']
        self.assertIn(
            'entire await_timeout budget of 600 seconds was consumed', msg)

    def test_an_instance_needing_no_replacement_gets_the_whole_budget(self):
        # No delete and no create happen on this path at all, so there
        # is nothing to deduct and the whole budget reaches the await.
        client = self._run(
            await_instance=True,
            existing={
                'uuid': 'notreallyauuid',
                'name': 'test',
                'cpus': 1,
                'memory': 1024,
                'namespace': 'ns',
                'interfaces': [],
                'disk_spec': [
                    {'base': 'cirros', 'bus': None, 'size': 8, 'type': 'disk'}
                ]
            })

        client.create_instance.assert_not_called()
        _args, kwargs = client.await_instance_create.call_args
        self.assertEqual(600, kwargs['timeout'])

    def test_the_chosen_path_is_recorded_in_the_log(self):
        # The fallback is otherwise invisible: an operator debugging a
        # recurrence from the task output alone cannot tell whether the
        # fix engaged or the module quietly took the old behaviour.
        module = self._run_module(await_instance=True)
        self.assertIn('Client accepts a create timeout, so the create will '
                      'not wait', module.exit_json.call_args[1]['log'])

        module = self._run_module(
            await_instance=True, client_takes_timeout=False)
        self.assertIn('Client predates the create timeout argument, so the '
                      'create will wait and what it spends is deducted from '
                      'the await budget instead',
                      module.exit_json.call_args[1]['log'])


class SfInstanceDeleteBoundTestCase(base.ShakenFistTestCase):
    """_delete_and_wait() must hold its advertised 180 second bound.

    Issue 3851: the client is built with ASYNC_BLOCK, so a plain
    delete_instance() ran its own poll loop for up to 3600 seconds inside
    the first iteration. The 180 was never a deadline, only a "do not
    start another attempt after this" check evaluated between iterations,
    so a stuck instance held the task for an hour -- with no budget at
    all around it on the state=absent path.
    """

    def _run(self, get_results):
        log = []
        client = mock.MagicMock()
        client.get_instance.side_effect = get_results
        # One simulated second per clock read, and sleeping costs
        # nothing, so a stuck instance runs the loop to its bound in
        # milliseconds of real time.
        clock = itertools.count()
        with mock.patch.object(
                sf_instance.time, 'monotonic',
                side_effect=lambda: next(clock)), \
                mock.patch.object(sf_instance.time, 'sleep'):
            result = sf_instance._delete_and_wait(
                client, log, 'notreallyauuid', 'ns')
        return result, client, next(clock)

    def test_the_delete_is_asked_not_to_wait(self):
        # async_request=True is what makes the client return after the
        # DELETE is accepted instead of polling against its own hour long
        # ASYNC_BLOCK deadline; it returns {} rather than the instance,
        # which this function never reads.
        result, client, _ = self._run([{'state': 'deleted'}])
        self.assertIsNone(result)
        client.delete_instance.assert_called_once_with(
            'notreallyauuid', namespace='ns', async_request=True)

    def test_polling_observes_the_deletion(self):
        result, client, _ = self._run(
            [{'state': 'created'}, {'state': 'created'},
             {'state': 'deleted'}])
        self.assertIsNone(result)
        self.assertEqual(3, client.get_instance.call_count)

    def test_a_vanished_instance_is_a_successful_deletion(self):
        result, _, _ = self._run(
            sf_instance.apiclient.ResourceNotFoundException())
        self.assertIsNone(result)

    def test_a_stuck_instance_returns_within_the_stated_bound(self):
        stuck = {'state': 'created'}
        result, client, elapsed = self._run(itertools.repeat(stuck))

        # Control returned with the instance still there, inside the
        # bound the function advertises rather than an hour after it.
        self.assertEqual(stuck, result)
        self.assertLess(elapsed, 200)

        # And the DELETE was enqueued once, not once per second: 180
        # deletion operations against an instance that is already stuck
        # is the failure mode a non-blocking retrying loop would have.
        self.assertEqual(1, client.delete_instance.call_count)


class SfInstanceAPIErrorLogTestCase(base.ShakenFistTestCase):
    """An API failure must fail through fail_json() with the log.

    Issue 4060: the log carries the dirtiness reasoning -- the only
    record of why the module decided to destroy and recreate an
    instance. The create and delete calls were unguarded, so an
    APIException escaped to ansible as a bare module crash and the log
    was discarded at exactly the moment it became useful: a create
    failure is usually the consequence of a dirtiness decision the
    operator did not expect.
    """

    PARAMS = {
        'name': 'test', 'uuid': None, 'cpu': 1, 'ram': 1024,
        'disks': ['8@cirros'], 'diskspecs': None, 'networks': None,
        'networkspecs': None, 'ssh_key': None, 'user_data': None,
        'placement': None, 'video': None, 'nvram_template': None,
        'configdrive': None, 'side_channels': None, 'uefi': None,
        'secureboot': None, 'metadata': None, 'state': 'present',
        'await': False, 'await_timeout': 600,
        'api_url': 'http://localhost:13000', 'namespace': 'ns',
        'key': 'notreallyakey',
    }

    # Dirty on cpu alone, so every present-path test's log carries a
    # 'Instance dirty: cpu has changed' line -- the evidence the module
    # must not discard.
    EXISTING_DIRTY = {
        'uuid': 'notreallyauuid', 'name': 'test', 'cpus': 2,
        'memory': 1024, 'namespace': 'ns', 'interfaces': [],
        'disk_spec': [
            {'base': 'cirros', 'bus': None, 'size': 8, 'type': 'disk'}
        ],
    }

    def _run(self, client, state='present', expect_failure=True):
        params = dict(self.PARAMS)
        params['state'] = state

        module = mock.MagicMock()
        module.params = params
        module.check_mode = False
        module.exit_json.side_effect = _Succeeded
        module.fail_json.side_effect = _Failed

        # One simulated second per clock read and free sleeps, so the
        # deletion poll in _delete_and_wait() costs no real time.
        clock = itertools.count()
        with mock.patch.object(
                sf_instance, 'AnsibleModule', return_value=module), \
                mock.patch.object(
                    sf_instance, 'make_client', return_value=client), \
                mock.patch.object(
                    sf_instance.time, 'monotonic',
                    side_effect=lambda: next(clock)), \
                mock.patch.object(sf_instance.time, 'sleep'):
            self.assertRaises(
                _Failed if expect_failure else _Succeeded,
                sf_instance.run_module)

        return module

    def _msg_and_log(self, module):
        kwargs = module.fail_json.call_args[1]
        return kwargs['msg'], kwargs['log']

    def test_a_failed_create_reports_the_dirtiness_log(self):
        # The exact shape from the issue: a replacement was decided, the
        # old instance deleted, and then the create 409ed. The log must
        # arrive with the failure, carrying the reasoning.
        client = mock.MagicMock()
        client.get_instance.side_effect = [
            self.EXISTING_DIRTY, {'state': 'deleted'}]
        client.create_instance.side_effect = \
            sf_instance.apiclient.APIException('address 10.0.2.2 in use')

        msg, log = self._msg_and_log(self._run(client))
        self.assertEqual(
            'Instance creation failed: address 10.0.2.2 in use', msg)
        self.assertIn('Instance dirty: cpu has changed from 2 to 1', log)
        self.assertIn(msg, log)

    def test_a_failed_delete_for_update_reports_the_dirtiness_log(self):
        client = mock.MagicMock()
        client.get_instance.side_effect = [self.EXISTING_DIRTY]
        client.delete_instance.side_effect = \
            sf_instance.apiclient.APIException('boom')

        module = self._run(client)
        msg, log = self._msg_and_log(module)
        self.assertEqual('Instance deletion for update failed: boom', msg)
        self.assertIn('Instance dirty: cpu has changed from 2 to 1', log)
        client.create_instance.assert_not_called()

    def test_a_failed_interface_read_reports_the_dirtiness_log(self):
        existing = dict(self.EXISTING_DIRTY)
        existing['interfaces'] = [{'uuid': 'notreallyanifaceuuid'}]
        client = mock.MagicMock()
        client.get_instance.side_effect = [existing]
        client.get_interface.side_effect = \
            sf_instance.apiclient.APIException('boom')

        msg, log = self._msg_and_log(self._run(client))
        self.assertEqual(
            'Comparing against the existing instance failed: boom', msg)
        self.assertIn('Instance dirty: cpu has changed from 2 to 1', log)

    def test_a_failed_existing_lookup_reports_the_log(self):
        client = mock.MagicMock()
        client.get_instance.side_effect = \
            sf_instance.apiclient.APIException('boom')

        msg, log = self._msg_and_log(self._run(client))
        self.assertEqual('Fetching the existing instance failed: boom', msg)
        self.assertIn('Will use identifier test', log)

    def test_a_failed_post_create_fetch_reports_the_log(self):
        client = mock.MagicMock()
        client.get_instance.side_effect = [
            sf_instance.apiclient.ResourceNotFoundException(),
            sf_instance.apiclient.APIException('boom')]
        client.create_instance.return_value = {
            'uuid': 'notreallyauuid', 'state': 'created'}

        msg, log = self._msg_and_log(self._run(client))
        self.assertEqual('Fetching the created instance failed: boom', msg)
        self.assertIn('Not awaiting instance', log)

    def test_an_absent_delete_failure_reports_the_log(self):
        client = mock.MagicMock()
        client.get_instance.side_effect = [self.EXISTING_DIRTY]
        client.delete_instance.side_effect = \
            sf_instance.apiclient.APIException('boom')

        msg, log = self._msg_and_log(self._run(client, state='absent'))
        self.assertEqual('Instance deletion failed: boom', msg)
        self.assertIn('Attempt deletion...', log)

    def test_an_absent_lookup_failure_reports_the_log(self):
        client = mock.MagicMock()
        client.get_instance.side_effect = \
            sf_instance.apiclient.APIException('boom')

        msg, _ = self._msg_and_log(self._run(client, state='absent'))
        self.assertEqual('Fetching the existing instance failed: boom', msg)

    def test_not_found_is_still_not_an_api_failure(self):
        # ResourceNotFoundException subclasses APIException in the real
        # client, so clause ordering matters: not-found must keep taking
        # its specific handler (a clean "nothing to delete") rather than
        # failing the task through the new generic guard.
        client = mock.MagicMock()
        client.get_instance.side_effect = \
            sf_instance.apiclient.ResourceNotFoundException()

        module = self._run(client, state='absent', expect_failure=False)
        module.fail_json.assert_not_called()
        self.assertFalse(module.exit_json.call_args[1]['changed'])


class SfInstanceCreateTimeoutDetectionTestCase(base.ShakenFistTestCase):
    """Feature detection, rather than a version test.

    The collection requires shakenfist-client unpinned, so the control
    node's client is whatever pip resolved. There is no version to test
    against which is not itself a guess about backports.
    """

    def test_a_new_client_is_detected(self):
        client = mock.MagicMock()
        client.create_instance = mock.create_autospec(
            lambda *args, timeout=None, **kwargs: None)
        self.assertTrue(sf_instance._create_accepts_timeout(client))

    def test_an_old_client_is_detected(self):
        client = mock.MagicMock()
        client.create_instance = mock.create_autospec(
            lambda *args, **kwargs: None)
        self.assertFalse(sf_instance._create_accepts_timeout(client))

    def test_a_callable_inspect_cannot_describe_is_assumed_old(self):
        # Some C implementations have no signature to read. Guessing
        # "new" there is a TypeError which stops every instance creation
        # in the fleet, so the unreadable case has to fall back.
        client = mock.MagicMock()
        client.create_instance = dict.update
        self.assertFalse(sf_instance._create_accepts_timeout(client))

    def test_a_bare_mock_is_assumed_old(self):
        # A MagicMock does not raise from inspect.signature() -- it
        # reports (*args, **kwargs), which has no timeout parameter.
        self.assertFalse(sf_instance._create_accepts_timeout(mock.MagicMock()))


# The body the server sends with a 507 a wait can clear (capacity_error()
# in shakenfist/external_api/base.py).
TRANSIENT_BODY = {
    'error': 'No nodes remaining at scheduling stage sufficient_idle_cpu',
    'status': 507,
    'stage': 'sufficient_idle_cpu',
    'transient': True,
}


def _refusal(body, exception='InsufficientResourcesException'):
    """A refusal as the client raises it, with body as the response text.

    The real APIException takes (message, method, url, status_code, text)
    and stores text as an attribute; the stub's exceptions are bare, so
    the attribute is set by hand. A dict body is serialised as the server
    would; anything else is used as the text unchanged.
    """
    text = json.dumps(body) if isinstance(body, dict) else body
    e = getattr(sf_instance.apiclient, exception)(
        'API request failed', 'POST', 'http://localhost:13000/instances',
        507, text)
    e.text = text
    return e


class _FakeClock:
    """A monotonic clock which moves only when the code under test sleeps."""

    def __init__(self):
        self.now = 0
        self.reads = 0
        self.sleeps = []

    def monotonic(self):
        self.reads += 1
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class SfInstanceTransientRefusalTestCase(base.ShakenFistTestCase):
    """Only a 507 the server marked transient is worth waiting out.

    The same four bodies the functional suite's wrapper is tested on
    (shakenfist/shakenfist#4474): the two copies of this rule must agree.
    """

    def test_transient_true_is_transient(self):
        self.assertTrue(sf_instance._transient_refusal(_refusal(TRANSIENT_BODY)))

    def test_transient_false_is_not_transient(self):
        body = dict(TRANSIENT_BODY, transient=False)
        self.assertFalse(sf_instance._transient_refusal(_refusal(body)))

    def test_no_transient_field_is_not_transient(self):
        # An address pool which is full answers 507 with only error and
        # status, and so does a server which predates the marker.
        body = {'error': 'network is congested', 'status': 507}
        self.assertFalse(sf_instance._transient_refusal(_refusal(body)))

    def test_a_non_json_body_is_not_transient(self):
        self.assertFalse(sf_instance._transient_refusal(
            _refusal('<html>507 Insufficient Storage</html>')))

    def test_a_truthy_transient_which_is_not_true_is_not_transient(self):
        # Exactly True, as the server writes it, rather than anything a
        # proxy or a future server might send that happens to be truthy.
        body = dict(TRANSIENT_BODY, transient='yes')
        self.assertFalse(sf_instance._transient_refusal(_refusal(body)))

    def test_a_json_body_which_is_not_an_object_is_not_transient(self):
        self.assertFalse(sf_instance._transient_refusal(_refusal('[true]')))

    def test_another_status_is_never_transient(self):
        # A 409 carrying the same body is still not a capacity refusal.
        e = _refusal(TRANSIENT_BODY, exception='ResourceStateConflictException')
        self.assertFalse(sf_instance._transient_refusal(e))

    def test_an_exception_without_text_is_not_transient(self):
        self.assertFalse(sf_instance._transient_refusal(
            sf_instance.apiclient.InsufficientResourcesException()))


class SfInstancePreflightCapacityAbortTestCase(base.ShakenFistTestCase):
    """The two exact preflight abort messages which mean "no room".

    These are the fallback for a server which does not publish
    error_transient on the instance (shakenfist/shakenfist#4568); the
    class below covers a server which does. The strings are named here
    on purpose: a server change which rewords either should fail this
    test, not quietly stop the wait engaging.
    """

    def test_both_capacity_messages_in_both_states_match(self):
        for message in ('Unable to find suitable node', 'Too many start attempts'):
            for state in ('preflight-error', 'error'):
                self.assertTrue(
                    sf_instance._preflight_capacity_abort(
                        {'state': state, 'error_message': message}),
                    '%s in %s should match' % (message, state))

    def test_other_preflight_aborts_do_not_match(self):
        for message in (
                'No node satisfies the requested affinity constraints: x',
                'Too many start attempts, and no node satisfies the '
                'requested affinity constraints: x',
                'Requested node lacks resources',
                'Requested node is not currently an active node',
                'scheduling failed', None):
            self.assertFalse(
                sf_instance._preflight_capacity_abort(
                    {'state': 'error', 'error_message': message}),
                '%s should not match' % message)

    def test_a_healthy_or_missing_instance_does_not_match(self):
        self.assertFalse(sf_instance._preflight_capacity_abort(
            {'state': 'created',
             'error_message': 'Unable to find suitable node'}))
        self.assertFalse(sf_instance._preflight_capacity_abort(None))
        self.assertFalse(sf_instance._preflight_capacity_abort({}))


class SfInstanceMarkedPreflightAbortTestCase(base.ShakenFistTestCase):
    """A server which marks the abort is believed, in preference to prose.

    Issue 4568 gave the preflight abort the same transient marker a 507
    body carries. Gating on it rather than on the message is what stops
    this module replaying a refusal the server has already called
    permanent -- the mistake the transient-capacity-refusals push audit
    found in the functional suite's own wrapper.
    """

    def test_a_marked_transient_abort_matches_whatever_the_message_says(self):
        for state in ('preflight-error', 'error'):
            self.assertTrue(sf_instance._preflight_capacity_abort(
                {'state': state,
                 'error_message': 'some future wording of no room',
                 'error_stage': 'sufficient_idle_cpu',
                 'error_transient': True}))

    def test_a_marked_permanent_abort_does_not_match(self):
        # Even carrying one of the two legacy messages: the marker wins,
        # because the server is the only thing which knows whether the
        # stage it refused at can be cleared by waiting.
        self.assertFalse(sf_instance._preflight_capacity_abort(
            {'state': 'error',
             'error_message': 'Too many start attempts',
             'error_stage': 'cpu_max_per_instance',
             'error_transient': False}))

    def test_an_unmarked_error_with_the_field_present_does_not_match(self):
        self.assertFalse(sf_instance._preflight_capacity_abort(
            {'state': 'error',
             'error_message': 'Missing network',
             'error_stage': None,
             'error_transient': False}))

    def test_the_marker_is_still_read_with_the_state_check(self):
        self.assertFalse(sf_instance._preflight_capacity_abort(
            {'state': 'created',
             'error_message': None,
             'error_stage': None,
             'error_transient': False}))


class SfInstanceAwaitRecordGoneTestCase(base.ShakenFistTestCase):
    """_await_record_gone() treats only not found and deleted as gone."""

    def _run(self, lookups, deadline=600):
        clock = _FakeClock()
        log = []
        client = mock.MagicMock()
        client.get_instance.side_effect = lookups
        with mock.patch.object(
                sf_instance.time, 'monotonic', side_effect=clock.monotonic), \
                mock.patch.object(sf_instance, '_sleep', clock.sleep):
            gone = sf_instance._await_record_gone(
                client, log, 'test', 'ns', deadline)
        return gone, client, clock

    def test_not_found_is_gone(self):
        gone, client, _ = self._run(
            sf_instance.apiclient.ResourceNotFoundException())
        self.assertTrue(gone)
        client.delete_instance.assert_not_called()

    def test_an_error_record_is_deleted_by_uuid_and_followed_to_deleted(self):
        gone, client, _ = self._run([
            {'uuid': 'refused', 'state': 'error'},
            {'uuid': 'refused', 'state': 'error'},
            {'uuid': 'refused', 'state': 'deleted'}])
        self.assertTrue(gone)
        client.delete_instance.assert_called_once_with(
            'refused', async_request=True)
        self.assertEqual(
            [mock.call('test', namespace='ns'), mock.call('refused'),
             mock.call('refused')],
            client.get_instance.call_args_list)

    def test_a_transitional_error_record_is_not_deleted_until_it_settles(self):
        # A delete request aborts the instance's outstanding operations,
        # so sent while the server's own delete is queued it would cancel
        # that delete and itself end in state error.
        gone, client, _ = self._run([
            {'uuid': 'refused', 'state': 'initial-error'},
            {'uuid': 'refused', 'state': 'initial-error'},
            {'uuid': 'refused', 'state': 'error'},
            {'uuid': 'refused', 'state': 'deleted'}])
        self.assertTrue(gone)
        self.assertEqual(1, client.delete_instance.call_count)
        # Three lookups had happened when the delete was sent.
        self.assertEqual(4, client.get_instance.call_count)

    def test_a_healthy_instance_of_the_name_is_never_deleted_or_gone(self):
        # Some other instance holds the name. Replaying would create a
        # second, so the wait runs out instead -- and it must not delete
        # an instance it did not create.
        gone, client, clock = self._run(
            itertools.repeat({'uuid': 'other', 'state': 'created'}),
            deadline=60)
        self.assertFalse(gone)
        client.delete_instance.assert_not_called()
        self.assertEqual(60, clock.now)

    def test_a_record_which_never_goes_is_not_gone_at_the_deadline(self):
        gone, _, clock = self._run(
            itertools.repeat({'uuid': 'refused', 'state': 'error'}),
            deadline=60)
        self.assertFalse(gone)
        self.assertEqual(60, clock.now)
        # Polled every five seconds, not spun.
        self.assertEqual(12, len(clock.sleeps))


class SfInstanceCapacityWaitTestCase(base.ShakenFistTestCase):
    """capacity_wait replays a create refused for capacity, and only that.

    A week of CI under-cloud refusals measured in October 2026 found that
    every in-job capacity refusal failed its build outright, although most
    would have been placed within half an hour. The module now waits, when
    asked to, for a 507 the server marked transient and for a preflight
    abort for capacity -- and with capacity_wait at its default of 0
    behaves exactly as it did before the option existed.
    """

    PARAMS = dict(SfInstanceCreateBudgetTestCase.PARAMS)
    WHEN = datetime.datetime(2026, 10, 18, tzinfo=datetime.timezone.utc)

    # The refused record a 507 leaves behind, as a lookup by name finds it
    # once the server's own delete has parked it in state error.
    REFUSED = {'uuid': 'refused', 'name': 'test', 'state': 'error'}
    DELETED = {'uuid': 'refused', 'name': 'test', 'state': 'deleted'}

    def _created(self, uuid='created'):
        return {'uuid': uuid, 'name': 'test', 'state': 'created'}

    def _run(self, creates, lookups=None, capacity_wait=1800,
             await_instance=False, awaits=None, instances=None, jitter=0,
             create_seconds=0, expect_failure=False, await_placement=False,
             client_takes_timeout=True, dependency_wait=0, clusterops=None,
             timeouts_spend_clock=False, check_mode=False):
        """Run the module against a scripted client and a fake clock.

        creates and awaits are the outcomes of successive
        create_instance() and await_instance_create() calls, an exception
        to raise or a value to return. lookups maps an instance reference
        to the outcomes of successive get_instance() calls for it; the
        last repeats. Every client call is recorded, in order, in
        self.calls, with the fake clock's time for creates.
        client_takes_timeout False builds a create_instance() which
        predates the timeout argument. clusterops are the outcomes of
        successive get_instance_clusteroperations() calls, which is what
        dependency_wait consults; the last repeats. timeouts_spend_clock
        makes an await which raises TimeoutException advance the fake
        clock by its timeout, as a real one would.
        """
        params = dict(self.PARAMS)
        params['await'] = await_instance
        params['await_placement'] = await_placement
        params['await_timeout'] = 600
        params['capacity_wait'] = capacity_wait
        params['dependency_wait'] = dependency_wait

        module = mock.MagicMock()
        module.params = params
        module.check_mode = check_mode
        module.exit_json.side_effect = _Succeeded
        module.fail_json.side_effect = _Failed

        clock = _FakeClock()
        calls = []
        creates = list(creates)
        awaits = list(awaits or [])
        lookups = {ref: list(outcomes)
                   for ref, outcomes in (lookups or {}).items()}
        lookups.setdefault(
            'test', [sf_instance.apiclient.ResourceNotFoundException()])
        lookups.setdefault('created', [self._created()])

        def outcome(value):
            if isinstance(value, Exception):
                raise value
            return value

        # A real function, so that _create_accepts_timeout() sees the
        # timeout argument (or, for an old client, does not) and an
        # awaited create is passed timeout=0 only when it can take it.
        if client_takes_timeout:
            def create_instance(*args, timeout=None, **kwargs):
                calls.append(('create', clock.now, timeout))
                clock.now += create_seconds
                return outcome(creates.pop(0))
        else:
            def create_instance(*args, **kwargs):
                calls.append(('create', clock.now, kwargs.get('timeout')))
                clock.now += create_seconds
                return outcome(creates.pop(0))

        def get_instance(ref, namespace=None):
            calls.append(('get', ref, namespace))
            responses = lookups[ref]
            return outcome(
                responses.pop(0) if len(responses) > 1 else responses[0])

        def await_instance_create(uuid, timeout=None):
            calls.append(('await', uuid, timeout))
            result = awaits.pop(0) if awaits else None
            if (timeouts_spend_clock and
                    isinstance(result, sf_instance.apiclient.TimeoutException)):
                clock.now += timeout
            return outcome(result)

        clusterops = list(clusterops or [])

        def get_instance_clusteroperations(uuid, **kwargs):
            calls.append(('clusterops', uuid))
            if not clusterops:
                return []
            return outcome(
                clusterops.pop(0) if len(clusterops) > 1 else clusterops[0])

        def get_instances(*args, **kwargs):
            calls.append(('get_instances', ))
            return instances or []

        def delete_instance(ref, **kwargs):
            calls.append(('delete', ref, kwargs))

        client = mock.MagicMock()
        client.create_instance = mock.create_autospec(
            create_instance, side_effect=create_instance)
        client.get_instance.side_effect = get_instance
        client.await_instance_create.side_effect = await_instance_create
        client.get_instance_clusteroperations.side_effect = (
            get_instance_clusteroperations)
        client.get_instances.side_effect = get_instances
        client.delete_instance.side_effect = delete_instance

        self.jitter = mock.MagicMock(return_value=jitter)
        with mock.patch.object(
                sf_instance, 'AnsibleModule', return_value=module), \
                mock.patch.object(
                    sf_instance, 'make_client', return_value=client), \
                mock.patch.object(
                    sf_instance.time, 'monotonic',
                    side_effect=clock.monotonic), \
                mock.patch.object(sf_instance, '_sleep', clock.sleep), \
                mock.patch.object(sf_instance, '_jitter', self.jitter), \
                mock.patch.object(
                    sf_instance, '_utcnow', return_value=self.WHEN):
            self.assertRaises(
                _Failed if expect_failure else _Succeeded,
                sf_instance.run_module)

        self.module = module
        self.client = client
        self.clock = clock
        self.calls = calls
        return module

    def _calls(self, kind):
        return [c for c in self.calls if c[0] == kind]

    def _waited(self):
        if self.module.exit_json.called:
            return self.module.exit_json.call_args[1]['capacity_waited']
        return self.module.fail_json.call_args[1]['capacity_waited']

    def _fails_at_once(self, refusal):
        module = self._run([refusal], expect_failure=True)
        kwargs = module.fail_json.call_args[1]
        self.assertEqual('Instance creation failed: %s' % refusal,
                         kwargs['msg'])
        self.assertEqual(1, len(self._calls('create')))
        self.assertEqual([], self._calls('get_instances'))
        self.assertEqual([], self._calls('delete'))
        self.assertNotIn('capacity_waited', kwargs)

    def test_capacity_wait_zero_fails_a_transient_507_at_once_as_before(self):
        refusal = _refusal(TRANSIENT_BODY)
        module = self._run([refusal], capacity_wait=0, expect_failure=True)

        # The same call, with the same arguments, as before the option
        # existed -- and nothing else asked of the server or the clock.
        module.fail_json.assert_called_once_with(
            msg='Instance creation failed: %s' % refusal, meta=None,
            log=mock.ANY)
        self.assertEqual(
            [('get', 'test', 'ns'), ('create', 0, None)], self.calls)
        self.assertEqual(1, self.clock.reads)
        self.assertEqual([], self.clock.sleeps)
        self.jitter.assert_not_called()

    def test_capacity_wait_zero_does_not_read_back_a_preflight_abort(self):
        failure = Exception('failed to start (marked as error state, ...)')
        module = self._run(
            [{'uuid': 'aborted', 'state': 'initial'}], capacity_wait=0,
            await_instance=True, awaits=[failure], expect_failure=True)

        module.fail_json.assert_called_once_with(
            msg='Waiting for instance failed: %s' % failure, meta=None,
            log=mock.ANY)
        self.assertEqual(
            [('get', 'test', 'ns'), ('create', 0, 0),
             ('await', 'aborted', 600)], self.calls)
        self.assertEqual(2, self.clock.reads)

    def test_a_transient_507_then_success_replays_once_and_reports_placed(self):
        self._run(
            [_refusal(TRANSIENT_BODY), self._created()],
            lookups={
                'test': [sf_instance.apiclient.ResourceNotFoundException(),
                         self.REFUSED],
                'refused': [self.DELETED],
            },
            instances=[
                {'name': 'test', 'namespace': 'ns'},
                {'name': 'sf1', 'namespace': 'ns'},
                {'name': 'sf2', 'namespace': 'ns'},
                {'name': 'elsewhere', 'namespace': 'other'},
            ])

        self.assertEqual(2, len(self._calls('create')))
        self.assertTrue(self.module.exit_json.call_args[1]['changed'])
        self.assertEqual({
            'seconds': 60,
            'attempts': 2,
            'outcome': 'placed',
            'refusals': [{
                'at': '2026-10-18T00:00:00+00:00',
                'kind': 'api',
                'stage': 'sufficient_idle_cpu',
                'message': TRANSIENT_BODY['error'],
            }],
            # The refused record, and the instance in another namespace,
            # are not the build's.
            'namespace_instances': 2,
        }, self._waited())

    def test_an_unmarked_507_fails_at_once(self):
        self._fails_at_once(
            _refusal({'error': 'network is congested', 'status': 507}))

    def test_a_transient_false_507_fails_at_once(self):
        self._fails_at_once(_refusal(dict(TRANSIENT_BODY, transient=False)))

    def test_a_non_json_507_fails_at_once(self):
        self._fails_at_once(_refusal('<html>507 Insufficient Storage</html>'))

    def test_a_409_fails_at_once(self):
        self._fails_at_once(
            _refusal(TRANSIENT_BODY,
                     exception='ResourceStateConflictException'))

    def test_replays_are_at_least_60_seconds_apart(self):
        refusal = _refusal(TRANSIENT_BODY)
        self._run(
            [refusal, refusal, refusal, self._created()],
            lookups={
                'test': [sf_instance.apiclient.ResourceNotFoundException(),
                         self.REFUSED],
                'refused': [self.DELETED],
            },
            jitter=7)

        times = [c[1] for c in self._calls('create')]
        self.assertEqual([0, 67, 134, 201], times)
        for earlier, later in zip(times, times[1:]):
            self.assertGreaterEqual(later - earlier, 60)
        self.jitter.assert_called_with(0, 15)
        self.assertEqual(3, self.jitter.call_count)

    def test_the_namespace_is_counted_once_at_the_first_refusal(self):
        refusal = _refusal(TRANSIENT_BODY)
        self._run(
            [refusal, refusal, self._created()],
            lookups={
                'test': [sf_instance.apiclient.ResourceNotFoundException(),
                         self.REFUSED],
                'refused': [self.DELETED],
            })
        self.assertEqual(1, len(self._calls('get_instances')))

    def test_the_refused_record_is_awaited_by_name_before_the_replay(self):
        self._run(
            [_refusal(TRANSIENT_BODY), self._created()],
            lookups={
                'test': [sf_instance.apiclient.ResourceNotFoundException(),
                         {'uuid': 'refused', 'state': 'initial-error'}],
                'refused': [{'uuid': 'refused', 'state': 'error'},
                            self.DELETED],
            })

        # A 507 names no uuid, so the record is found by name, followed by
        # the uuid that lookup returned, acknowledged with a delete once
        # the server's own delete has parked it in state error, and gone
        # before the replay is sent.
        self.assertEqual([
            ('get', 'test', 'ns'),
            ('create', 0, None),
            ('get_instances', ),
            ('get', 'test', 'ns'),
            ('get', 'refused', None),
            ('delete', 'refused', {'async_request': True}),
            ('get', 'refused', None),
            ('create', 60, None),
            ('get', 'created', None),
        ], self.calls)

    def test_a_preflight_abort_record_is_awaited_by_uuid_before_the_replay(self):
        aborted = {'uuid': 'aborted', 'name': 'test', 'state': 'error',
                   'error_message': 'Unable to find suitable node'}
        self._run(
            [{'uuid': 'aborted', 'state': 'initial'},
             {'uuid': 'created', 'state': 'initial'}],
            lookups={'aborted': [aborted, aborted, dict(aborted, state='deleted')]},
            await_instance=True,
            awaits=[Exception('failed to start (marked as error state, ...)')])

        self.assertEqual([
            ('get', 'test', 'ns'),
            ('create', 0, 0),
            ('await', 'aborted', 600),
            # Read back to tell a capacity abort from any other error.
            ('get', 'aborted', None),
            ('get_instances', ),
            # Then the record, by its uuid -- never by name.
            ('get', 'aborted', None),
            ('delete', 'aborted', {'async_request': True}),
            ('get', 'aborted', None),
            ('create', 60, 0),
            ('await', 'created', 600),
            ('get', 'created', None),
        ], self.calls)

    def test_a_preflight_unable_to_find_suitable_node_is_replayed(self):
        aborted = {'uuid': 'aborted', 'name': 'test',
                   'state': 'preflight-error',
                   'error_message': 'Unable to find suitable node'}
        self._run(
            [{'uuid': 'aborted', 'state': 'initial'},
             {'uuid': 'created', 'state': 'initial'}],
            lookups={'aborted': [aborted, dict(aborted, state='error'),
                                 dict(aborted, state='deleted')]},
            await_instance=True,
            awaits=[Exception('failed to start (marked as error state, ...)')])

        self.assertEqual(2, len(self._calls('create')))
        waited = self._waited()
        self.assertEqual('placed', waited['outcome'])
        self.assertEqual(
            [{'at': '2026-10-18T00:00:00+00:00', 'kind': 'preflight',
              'stage': None, 'message': 'Unable to find suitable node'}],
            waited['refusals'])

    def test_a_preflight_affinity_abort_is_not_replayed(self):
        aborted = {'uuid': 'aborted', 'name': 'test', 'state': 'error',
                   'error_message': 'No node satisfies the requested '
                                    'affinity constraints: x'}
        failure = Exception('failed to start (marked as error state, ...)')
        module = self._run(
            [{'uuid': 'aborted', 'state': 'initial'}],
            lookups={'aborted': [aborted]},
            await_instance=True, awaits=[failure], expect_failure=True)

        kwargs = module.fail_json.call_args[1]
        self.assertEqual('Waiting for instance failed: %s' % failure,
                         kwargs['msg'])
        self.assertNotIn('capacity_waited', kwargs)
        self.assertEqual(1, len(self._calls('create')))
        self.assertEqual([], self._calls('delete'))

    def test_an_exhausted_wait_message_starts_with_the_server_text(self):
        refusal = _refusal(TRANSIENT_BODY)
        module = self._run(
            [refusal] * 20, capacity_wait=600,
            lookups={
                'test': [sf_instance.apiclient.ResourceNotFoundException(),
                         self.REFUSED],
                'refused': [self.DELETED],
            },
            expect_failure=True)

        # What the module said before the wait existed, unchanged, and
        # then what the wait did. kerbside-patches' automatic retry of
        # infrastructure failures matches the server's text in job logs.
        msg = module.fail_json.call_args[1]['msg']
        self.assertTrue(
            msg.startswith('Instance creation failed: %s' % refusal), msg)
        self.assertIn('No nodes remaining at scheduling stage', msg)
        self.assertTrue(
            msg.endswith('(waited 600 seconds for capacity over 11 attempts: '
                         'the next replay would have been sent after the '
                         'capacity_wait budget of 600 seconds ran out)'),
            msg)

        # No replay is sent after the budget: one every 60 seconds from 0
        # up to and including 600, and no twelfth at 660.
        times = [c[1] for c in self._calls('create')]
        self.assertEqual(list(range(0, 601, 60)), times)

        waited = self._waited()
        self.assertEqual('exhausted', waited['outcome'])
        self.assertEqual(11, waited['attempts'])
        self.assertEqual(600, waited['seconds'])
        self.assertEqual(11, len(waited['refusals']))

    def test_an_exhausted_preflight_wait_reports_the_abort_message(self):
        aborted = {'uuid': 'aborted', 'name': 'test', 'state': 'error',
                   'error_message': 'Too many start attempts'}
        module = self._run(
            [{'uuid': 'aborted', 'state': 'initial'}], capacity_wait=30,
            lookups={'aborted': [aborted]},
            await_instance=True,
            awaits=[Exception('failed to start (marked as error state, ...)')],
            expect_failure=True)

        # One attempt, in the singular, and the reason no replay was sent
        # in the message itself rather than only in the log.
        self.assertEqual(
            'Waiting for instance failed: Too many start attempts (waited 0 '
            'seconds for capacity over 1 attempt: the next replay would have '
            'been sent after the capacity_wait budget of 30 seconds ran out)',
            module.fail_json.call_args[1]['msg'])

    def test_a_budget_shorter_than_the_spacing_never_replays(self):
        module = self._run(
            [_refusal(TRANSIENT_BODY)], capacity_wait=59,
            expect_failure=True)
        self.assertEqual(1, len(self._calls('create')))
        self.assertEqual([], self._calls('delete'))
        self.assertEqual('exhausted', self._waited()['outcome'])
        self.assertIn('the next replay would have been sent after',
                      ' '.join(module.fail_json.call_args[1]['log']))

    def test_a_record_which_never_goes_exhausts_the_wait(self):
        module = self._run(
            [_refusal(TRANSIENT_BODY)], capacity_wait=600,
            lookups={
                'test': [sf_instance.apiclient.ResourceNotFoundException(),
                         {'uuid': 'refused', 'state': 'initial-error'}],
                'refused': [{'uuid': 'refused', 'state': 'initial-error'}],
            },
            expect_failure=True)

        # The name is never reused while the record still holds it.
        self.assertEqual(1, len(self._calls('create')))
        self.assertEqual(600, self._waited()['seconds'])
        self.assertIn('still held its name',
                      ' '.join(module.fail_json.call_args[1]['log']))

    def test_a_failed_record_lookup_is_not_replayed(self):
        # Only the create's own refusal is replayed: a failure of any
        # other call fails the task, as it always did.
        module = self._run(
            [_refusal(TRANSIENT_BODY)],
            lookups={
                'test': [sf_instance.apiclient.ResourceNotFoundException(),
                         {'uuid': 'refused', 'state': 'initial-error'}],
                'refused': [sf_instance.apiclient.APIException('boom')],
            },
            expect_failure=True)

        self.assertEqual(
            'Waiting for the refused instance to be deleted failed: boom',
            module.fail_json.call_args[1]['msg'])
        self.assertEqual(1, len(self._calls('create')))

        # What the wait did is still returned, and the five seconds it
        # spent polling the record before the lookup failed are counted.
        waited = self._waited()
        self.assertEqual('failed', waited['outcome'])
        self.assertEqual(5, waited['seconds'])
        self.assertEqual(1, waited['attempts'])
        self.assertEqual(1, len(waited['refusals']))

    def test_a_replay_refused_for_another_reason_returns_the_wait(self):
        unmarked = _refusal({'error': 'network is congested', 'status': 507})
        module = self._run(
            [_refusal(TRANSIENT_BODY), unmarked],
            lookups={
                'test': [sf_instance.apiclient.ResourceNotFoundException(),
                         self.REFUSED],
                'refused': [self.DELETED],
            },
            expect_failure=True)

        # The failure reads as it would have without a wait, and what the
        # wait did before it comes with it.
        self.assertEqual('Instance creation failed: %s' % unmarked,
                         module.fail_json.call_args[1]['msg'])
        self.assertEqual({
            'seconds': 60,
            'attempts': 2,
            'outcome': 'failed',
            'refusals': [{
                'at': '2026-10-18T00:00:00+00:00',
                'kind': 'api',
                'stage': 'sufficient_idle_cpu',
                'message': TRANSIENT_BODY['error'],
            }],
            'namespace_instances': 0,
        }, self._waited())

    def test_a_placed_replay_whose_read_back_fails_returns_the_wait(self):
        module = self._run(
            [_refusal(TRANSIENT_BODY), self._created()],
            lookups={
                'test': [sf_instance.apiclient.ResourceNotFoundException(),
                         self.REFUSED],
                'refused': [self.DELETED],
                'created': [sf_instance.apiclient.APIException('boom')],
            },
            expect_failure=True)

        self.assertEqual('Fetching the created instance failed: boom',
                         module.fail_json.call_args[1]['msg'])
        self.assertEqual('failed', self._waited()['outcome'])
        self.assertEqual(60, self._waited()['seconds'])

    def test_a_replay_whose_await_fails_otherwise_returns_the_wait(self):
        aborted = {'uuid': 'aborted', 'name': 'test', 'state': 'error',
                   'error_message': 'Unable to find suitable node'}
        affinity = {'uuid': 'created', 'name': 'test', 'state': 'error',
                    'error_message': 'No node satisfies the requested '
                                     'affinity constraints: x'}
        failure = Exception('failed to start (marked as error state, ...)')
        module = self._run(
            [{'uuid': 'aborted', 'state': 'initial'},
             {'uuid': 'created', 'state': 'initial'}],
            lookups={'aborted': [aborted, aborted,
                                 dict(aborted, state='deleted')],
                     'created': [affinity]},
            await_instance=True, awaits=[failure, failure],
            expect_failure=True)

        self.assertEqual('Waiting for instance failed: %s' % failure,
                         module.fail_json.call_args[1]['msg'])
        waited = self._waited()
        self.assertEqual('failed', waited['outcome'])
        self.assertEqual(2, waited['attempts'])
        self.assertEqual(60, waited['seconds'])
        self.assertEqual(['preflight'],
                         [r['kind'] for r in waited['refusals']])

    def test_a_replay_left_no_await_budget_returns_the_wait(self):
        # Each create takes the whole await_timeout. The refused one's
        # time is the capacity wait's, but the accepted one's leaves the
        # await nothing, which fails on the zero budget branch. The
        # replay is long past its spacing, so it goes as soon as the
        # refused record's deletion (five seconds) has been seen.
        failure = Exception('timed out')
        module = self._run(
            [_refusal(TRANSIENT_BODY), {'uuid': 'created', 'state': 'initial'}],
            lookups={
                'test': [sf_instance.apiclient.ResourceNotFoundException(),
                         self.REFUSED],
                'refused': [self.DELETED],
            },
            await_instance=True, awaits=[failure], create_seconds=600,
            expect_failure=True)

        self.assertEqual([('await', 'created', 0)], self._calls('await'))
        msg = module.fail_json.call_args[1]['msg']
        self.assertTrue(msg.startswith(
            'The entire await_timeout budget of 600 seconds was consumed'),
            msg)
        waited = self._waited()
        self.assertEqual('failed', waited['outcome'])
        self.assertEqual(2, waited['attempts'])
        self.assertEqual(605, waited['seconds'])

    def test_failure_changes_nothing(self):
        # failure() only describes a failure; it must not make a later
        # report() on the success path say the task failed.
        capacity = sf_instance._CapacityWait(
            mock.MagicMock(), mock.MagicMock(), [], 1800, 'test', None)
        capacity.refusals.append({'kind': 'api'})
        self.assertEqual('failed',
                         capacity.failure()['capacity_waited']['outcome'])
        self.assertEqual('placed', capacity.report()['outcome'])

    def test_the_final_await_gets_the_full_await_timeout(self):
        # Each create takes five seconds. The refused attempt and the
        # wait after it come out of the capacity budget, not the await's;
        # only the accepted create's own five seconds are charged to
        # await_timeout, as they would have been without a refusal.
        self._run(
            [_refusal(TRANSIENT_BODY), {'uuid': 'created', 'state': 'initial'}],
            lookups={
                'test': [sf_instance.apiclient.ResourceNotFoundException(),
                         self.REFUSED],
                'refused': [self.DELETED],
            },
            await_instance=True, create_seconds=5)

        self.assertEqual([('await', 'created', 595)], self._calls('await'))
        self.assertEqual(60, self._waited()['seconds'])

    def test_every_replay_is_told_not_to_wait(self):
        refusal = _refusal(TRANSIENT_BODY)
        self._run(
            [refusal, refusal, {'uuid': 'created', 'state': 'initial'}],
            lookups={
                'test': [sf_instance.apiclient.ResourceNotFoundException(),
                         self.REFUSED],
                'refused': [self.DELETED],
            },
            await_instance=True)
        self.assertEqual([0, 0, 0], [c[2] for c in self._calls('create')])

    def test_capacity_waited_is_returned_on_success_as_not_refused(self):
        self._run([self._created()])
        self.assertEqual({
            'seconds': 0,
            'attempts': 1,
            'outcome': 'not_refused',
            'refusals': [],
            'namespace_instances': None,
        }, self._waited())
        self.assertEqual([], self._calls('get_instances'))

    # await_placement (shakenfist/actions#207). An unawaited create returns
    # once the instance reaches preflight, so a capacity abort which follows
    # was seen by nothing: the slim CI topologies' hypervisor creates died
    # of it five minutes later, as an SSH banner timeout.

    def test_a_placement_await_waits_out_preflight_and_does_not_boot(self):
        # The create must not wait (the bounded loop does), the instance
        # must be read until it leaves preflight, and the boot must not be
        # awaited -- that is what keeps the slim topologies' boots
        # overlapping.
        self._run(
            [{'uuid': 'created', 'state': 'initial'}],
            lookups={'created': [{'uuid': 'created', 'state': 'preflight'},
                                 {'uuid': 'created', 'state': 'creating'}]},
            await_placement=True)

        self.assertEqual([
            ('get', 'test', 'ns'),
            ('create', 0, 0),
            ('get', 'created', None),
            ('get', 'created', None),
            # The final read for the task's meta, as on every path.
            ('get', 'created', None),
        ], self.calls)
        self.assertEqual([5], self.clock.sleeps)
        self.assertEqual('not_refused', self._waited()['outcome'])

    def test_a_placement_await_replays_a_preflight_capacity_abort(self):
        # The abort which #207 lost. The placement wait sees the
        # transitional preflight-error, the read back sees the message, and
        # the record is acknowledged by uuid before the one replay.
        aborted = {'uuid': 'aborted', 'name': 'test', 'state': 'preflight',
                   'error_message': None}
        capacity = dict(aborted, state='preflight-error',
                        error_message='Unable to find suitable node')
        self._run(
            [{'uuid': 'aborted', 'state': 'initial'},
             {'uuid': 'created', 'state': 'initial'}],
            lookups={'aborted': [aborted, capacity,
                                 dict(capacity, state='error'),
                                 dict(capacity, state='error'),
                                 dict(capacity, state='deleted')]},
            await_placement=True)

        self.assertEqual([
            ('get', 'test', 'ns'),
            ('create', 0, 0),
            # The placement wait, until preflight gives its verdict.
            ('get', 'aborted', None),
            ('get', 'aborted', None),
            # Read back to tell a capacity abort from any other error.
            ('get', 'aborted', None),
            ('get_instances', ),
            # Then the record, by its uuid -- never by name.
            ('get', 'aborted', None),
            ('delete', 'aborted', {'async_request': True}),
            ('get', 'aborted', None),
            ('create', 60, 0),
            ('get', 'created', None),
            ('get', 'created', None),
        ], self.calls)
        self.assertEqual([], self._calls('await'))
        waited = self._waited()
        self.assertEqual('placed', waited['outcome'])
        self.assertEqual(2, waited['attempts'])
        self.assertEqual(
            [{'at': '2026-10-18T00:00:00+00:00', 'kind': 'preflight',
              'stage': None, 'message': 'Unable to find suitable node'}],
            waited['refusals'])

    def test_a_placement_await_fails_an_affinity_abort_at_once(self):
        # Waiting cannot satisfy an affinity constraint, so this is not
        # replayed, and the server's message reaches the task.
        error = 'No node satisfies the requested affinity constraints: x'
        aborted = {'uuid': 'aborted', 'name': 'test', 'state': 'error',
                   'error_message': error}
        module = self._run(
            [{'uuid': 'aborted', 'state': 'initial'}],
            lookups={'aborted': [aborted]},
            await_placement=True, expect_failure=True)

        kwargs = module.fail_json.call_args[1]
        self.assertEqual(
            'Waiting for instance placement failed: instance aborted is in '
            'state error: %s' % error, kwargs['msg'])
        self.assertIn(error, kwargs['msg'])
        self.assertNotIn('capacity_waited', kwargs)
        self.assertEqual(1, len(self._calls('create')))
        self.assertEqual([], self._calls('delete'))

    def test_a_placement_await_without_capacity_wait_fails_an_abort(self):
        # capacity_wait at 0 must not replay, nor read anything back: the
        # abort fails the task with the server's message, which is the
        # whole improvement over not awaiting placement.
        aborted = {'uuid': 'aborted', 'name': 'test', 'state': 'error',
                   'error_message': 'Unable to find suitable node'}
        module = self._run(
            [{'uuid': 'aborted', 'state': 'initial'}], capacity_wait=0,
            lookups={'aborted': [aborted]},
            await_placement=True, expect_failure=True)

        module.fail_json.assert_called_once_with(
            msg='Waiting for instance placement failed: instance aborted is '
                'in state error: Unable to find suitable node',
            meta=None, log=mock.ANY)
        self.assertEqual([
            ('get', 'test', 'ns'),
            ('create', 0, 0),
            ('get', 'aborted', None),
        ], self.calls)
        self.assertEqual([], self._calls('get_instances'))
        self.assertEqual([], self._calls('delete'))

    def test_a_placement_await_is_bounded_by_await_timeout(self):
        # An instance preflight never decides on must not hold the task
        # forever, nor be reported as placed: the wait polls, spends
        # exactly await_timeout, and names the state it was left in.
        module = self._run(
            [{'uuid': 'created', 'state': 'initial'}],
            lookups={'created': [{'uuid': 'created', 'state': 'preflight'}]},
            await_placement=True, expect_failure=True)

        self.assertEqual(
            'Instance created was not placed within the 600 second '
            'await_timeout (last state: preflight)',
            module.fail_json.call_args[1]['msg'])
        self.assertEqual(600, self.clock.now)
        self.assertLessEqual(sum(self.clock.sleeps), 600)
        self.assertLessEqual(max(self.clock.sleeps), 5)
        self.assertEqual([], self._calls('await'))
        self.assertEqual([], self._calls('delete'))

    def test_await_with_await_placement_makes_the_same_calls_as_await(self):
        # await supersedes await_placement, so a task setting both must
        # behave exactly as await alone did -- here through a preflight
        # abort and its replay, the path the two options share.
        aborted = {'uuid': 'aborted', 'name': 'test', 'state': 'error',
                   'error_message': 'Unable to find suitable node'}
        script = {
            'creates': [{'uuid': 'aborted', 'state': 'initial'},
                        {'uuid': 'created', 'state': 'initial'}],
            'lookups': {'aborted': [aborted, aborted,
                                    dict(aborted, state='deleted')]},
            'await_instance': True,
            'awaits': [
                Exception('failed to start (marked as error state, ...)')],
        }

        module = self._run(**script)
        await_calls = self.calls
        await_waited = module.exit_json.call_args[1]['capacity_waited']

        module = self._run(await_placement=True, **script)
        self.assertEqual(await_calls, self.calls)
        self.assertEqual(
            await_waited, module.exit_json.call_args[1]['capacity_waited'])
        self.assertIn('await_placement is covered by the full await, so '
                      'there is no separate wait for placement',
                      module.exit_json.call_args[1]['log'])

    def test_a_placement_await_replaces_an_instance_found_in_error(self):
        # An existing instance in state error is not an instance the
        # task's specification is satisfied by, however well it compares:
        # it is replaced, and what the placement wait then reports on is
        # the replacement (issue 4814). The errored record is a leftover
        # of some earlier run rather than this task's create, so clearing
        # it is not a capacity refusal and nothing is replayed.
        existing = {
            'uuid': 'existing',
            'name': 'test',
            'cpus': 1,
            'memory': 1024,
            'namespace': 'ns',
            'interfaces': [],
            'disk_spec': [
                {'base': 'cirros', 'bus': None, 'size': 8, 'type': 'disk'}
            ],
            'state': 'error',
            'error_message': 'Unable to find suitable node',
        }
        module = self._run(
            [self._created()],
            lookups={
                'test': [existing],
                'existing': [
                    existing,
                    {'uuid': 'existing', 'name': 'test', 'state': 'deleted'},
                ],
            },
            await_placement=True)

        self.assertEqual([
            ('get', 'test', 'ns'),
            ('get', 'existing', 'ns'),
            ('delete', 'existing', {'async_request': True}),
            ('get', 'existing', None),
            ('create', 5, 0),
            ('get', 'created', None),
            ('get', 'created', None),
        ], self.calls)
        self.assertTrue(module.exit_json.call_args[1]['changed'])
        self.assertEqual('not_refused', self._waited()['outcome'])

    def test_a_placement_wait_whose_read_fails_fails_as_an_api_error(self):
        # A failed read says nothing about where the instance went, so it
        # fails the task through _fail_api_error(), keeping the log, rather
        # than escaping run_module() or being taken for placed.
        error = sf_instance.apiclient.APIException('connection reset')
        module = self._run(
            [{'uuid': 'created', 'state': 'initial'}],
            lookups={'created': [error]},
            await_placement=True, expect_failure=True)

        kwargs = module.fail_json.call_args[1]
        self.assertEqual(
            'Waiting for instance placement failed: connection reset',
            kwargs['msg'])
        self.assertIn(kwargs['msg'], kwargs['log'])
        self.assertNotIn('capacity_waited', kwargs)
        self.assertEqual(1, len(self._calls('create')))
        self.assertEqual([], self._calls('delete'))

    def test_a_placement_wait_whose_read_fails_after_a_replay_returns_it(self):
        # The same failure after a replay must still return what the
        # capacity wait did, as every other failure after a refusal does.
        aborted = {'uuid': 'aborted', 'name': 'test', 'state': 'error',
                   'error_message': 'Unable to find suitable node'}
        error = sf_instance.apiclient.APIException('connection reset')
        module = self._run(
            [{'uuid': 'aborted', 'state': 'initial'},
             {'uuid': 'created', 'state': 'initial'}],
            lookups={'aborted': [aborted, aborted,
                                 dict(aborted, state='deleted')],
                     'created': [error]},
            await_placement=True, expect_failure=True)

        kwargs = module.fail_json.call_args[1]
        self.assertEqual(
            'Waiting for instance placement failed: connection reset',
            kwargs['msg'])
        self.assertEqual('failed', kwargs['capacity_waited']['outcome'])
        self.assertEqual(2, kwargs['capacity_waited']['attempts'])
        self.assertEqual(2, len(self._calls('create')))

    def test_a_placement_wait_after_a_replay_is_not_charged_the_capacity_wait(
            self):
        # Each create takes five seconds. The refused attempt and the
        # minute before its replay come out of the capacity budget, so the
        # replay's placement wait is handed await_timeout less only its own
        # create's five seconds, exactly as the first attempt's was.
        aborted = {'uuid': 'aborted', 'name': 'test', 'state': 'error',
                   'error_message': 'Unable to find suitable node'}
        module = self._run(
            [{'uuid': 'aborted', 'state': 'initial'},
             {'uuid': 'created', 'state': 'initial'}],
            lookups={'aborted': [aborted, aborted,
                                 dict(aborted, state='deleted')]},
            await_placement=True, create_seconds=5)

        log = module.exit_json.call_args[1]['log']
        self.assertIn('Awaiting placement of instance aborted for 595 '
                      'seconds (5 already spent)', log)
        self.assertIn('Awaiting placement of instance created for 595 '
                      'seconds (5 already spent)', log)
        self.assertEqual(60, self._waited()['seconds'])

    def test_a_placement_await_on_an_old_client_lets_the_create_wait(self):
        # A client which predates the timeout argument must not be handed
        # it (a TypeError would stop every create), and the log says so,
        # as it does for await.
        module = self._run(
            [{'uuid': 'created', 'state': 'initial'}],
            await_placement=True, client_takes_timeout=False)

        self.assertIn('Client predates the create timeout argument, so the '
                      'create will wait and what it spends is deducted from '
                      'the await budget instead',
                      module.exit_json.call_args[1]['log'])
        _args, kwargs = self.client.create_instance.call_args
        self.assertNotIn('timeout', kwargs)
        self.assertEqual([], self._calls('await'))

    def test_a_placement_await_fails_an_instance_in_an_unexpected_state(self):
        # Only creating and created are placed. A deleted instance, a
        # record with no state, or a state which is not even a string must
        # fail the task rather than be reported as placed.
        for state in ('deleted', None, 5):
            with self.subTest(state=state):
                read = {'uuid': 'created'}
                if state is not None:
                    read['state'] = state
                module = self._run(
                    [{'uuid': 'created', 'state': 'initial'}],
                    lookups={'created': [read]},
                    await_placement=True, expect_failure=True)

                kwargs = module.fail_json.call_args[1]
                self.assertEqual(
                    'Waiting for instance placement failed: instance '
                    'created is in unexpected state %s' % state,
                    kwargs['msg'])
                self.assertNotIn('capacity_waited', kwargs)
                self.assertEqual(1, len(self._calls('create')))
                self.assertEqual([], self._calls('delete'))

    def test_a_placement_await_fails_a_read_back_which_is_not_a_dict(self):
        # Nothing to read a state from, so nothing to wait for either:
        # one read, then a failure through fail_json() rather than an
        # AttributeError escaping run_module().
        module = self._run(
            [{'uuid': 'created', 'state': 'initial'}],
            lookups={'created': [None]},
            await_placement=True, expect_failure=True)

        self.assertEqual(
            'Waiting for instance placement failed: instance created could '
            'not be read back (got None)',
            module.fail_json.call_args[1]['msg'])
        self.assertEqual([
            ('get', 'test', 'ns'),
            ('create', 0, 0),
            ('get', 'created', None),
        ], self.calls)


class SfInstanceDependencyWaitTestCase(base.ShakenFistTestCase):
    """dependency_wait keeps waiting for an image which is still arriving.

    A create whose image is not cached anywhere can legitimately outlast
    a ten minute await -- issue 4748's slower transfer took 961 seconds --
    and the cluster's patience for it is now progress aware, so the
    client giving up at await_timeout is the same bug one layer up. With
    dependency_wait at its default of 0 the module behaves exactly as it
    did before the option existed.
    """

    # The capacity suite's scripted client and fake clock, borrowed
    # rather than inherited: subclassing it would run all of its own
    # tests a second time.
    PARAMS = SfInstanceCapacityWaitTestCase.PARAMS
    WHEN = SfInstanceCapacityWaitTestCase.WHEN
    _run = SfInstanceCapacityWaitTestCase._run
    _calls = SfInstanceCapacityWaitTestCase._calls
    _created = SfInstanceCapacityWaitTestCase._created

    FETCHING = [{'operation_type': 'artifact_fetch_op',
                 'uuid': 'fetch', 'state': 'executing'}]
    OTHER = [{'operation_type': 'node_inst_netdesc_op',
              'uuid': 'start', 'state': 'executing'}]

    def _timeout(self):
        return sf_instance.apiclient.TimeoutException('not created within')

    def test_default_makes_the_one_await_call_it_always_made(self):
        """The whole of the no-change claim: one call, one timeout, the
        message the module has always failed with, and not a single
        question asked of the cluster."""
        module = self._run(
            [self._created()], await_instance=True, awaits=[self._timeout()],
            expect_failure=True)

        self.assertEqual([('await', 'created', 600)], self._calls('await'))
        self.assertEqual([], self._calls('clusterops'))
        self.assertEqual(
            'Waiting for instance failed: not created within',
            module.fail_json.call_args[1]['msg'])
        # Including the log, which the module returns: a task which did
        # not ask for this should not be told that a budget of 0 seconds
        # has been spent.
        log = '\n'.join(module.fail_json.call_args[1]['log'])
        self.assertNotIn('dependency_wait', log)
        self.assertNotIn('image fetch', log)
        self.assertNotIn('dependency_waited', module.fail_json.call_args[1])

    def test_check_mode_reports_what_a_real_run_would(self):
        module = self._run([], dependency_wait=1800, check_mode=True)

        self.assertEqual([], self._calls('create'))
        self.assertEqual({'budget': 1800, 'seconds': 0, 'extensions': 0},
                         module.exit_json.call_args[1]['dependency_waited'])

    def test_an_outstanding_fetch_buys_another_slice(self):
        module = self._run(
            [self._created()], await_instance=True,
            awaits=[self._timeout(), None], dependency_wait=1800,
            clusterops=[self.FETCHING])

        self.assertEqual([('await', 'created', 600), ('await', 'created', 60)],
                         self._calls('await'))
        self.assertEqual({'budget': 1800, 'seconds': 60, 'extensions': 1},
                         module.exit_json.call_args[1]['dependency_waited'])

    def test_an_await_which_never_times_out_asks_nothing(self):
        """The cost of enabling it on a create which does not need it."""
        module = self._run(
            [self._created()], await_instance=True, dependency_wait=1800)

        self.assertEqual([], self._calls('clusterops'))
        self.assertEqual({'budget': 1800, 'seconds': 0, 'extensions': 0},
                         module.exit_json.call_args[1]['dependency_waited'])

    def test_nothing_but_a_fetch_extends_the_wait(self):
        """An instance stuck on its own start operation is not an image
        which is still arriving, and must still fail at await_timeout."""
        module = self._run(
            [self._created()], await_instance=True, awaits=[self._timeout()],
            dependency_wait=1800, clusterops=[self.OTHER],
            expect_failure=True)

        self.assertEqual([('await', 'created', 600)], self._calls('await'))
        self.assertEqual([('clusterops', 'created')],
                         self._calls('clusterops'))
        self.assertEqual(
            'Waiting for instance failed: not created within',
            module.fail_json.call_args[1]['msg'])

    def test_a_fetch_which_finishes_between_slices_ends_the_wait(self):
        self._run(
            [self._created()], await_instance=True,
            awaits=[self._timeout(), self._timeout()], dependency_wait=1800,
            clusterops=[self.FETCHING, []], expect_failure=True)

        self.assertEqual(2, len(self._calls('await')))
        self.assertEqual(2, len(self._calls('clusterops')))

    def test_the_budget_bounds_a_fetch_which_never_finishes(self):
        """Two slices of a 120 second budget and then the task fails,
        rather than waiting on a fetch forever."""
        module = self._run(
            [self._created()], await_instance=True,
            awaits=[self._timeout()] * 4, dependency_wait=120,
            clusterops=[self.FETCHING], expect_failure=True)

        self.assertEqual(
            [('await', 'created', 600), ('await', 'created', 60),
             ('await', 'created', 60)], self._calls('await'))
        self.assertEqual(
            'Waiting for instance failed: not created within',
            module.fail_json.call_args[1]['msg'])
        # The failure an operator most wants structured data for.
        self.assertEqual({'budget': 120, 'seconds': 120, 'extensions': 2},
                         module.fail_json.call_args[1]['dependency_waited'])

    def test_a_replay_after_a_dependency_extended_await_gets_a_full_await(
            self):
        """The extended await belongs to the attempt preflight then
        aborted for capacity, so the capacity clock already holds its
        seconds -- from that attempt's start to the replay's -- and
        await_timeout must not be charged for them a second time, nor
        credited with them."""
        aborted = {'uuid': 'aborted', 'name': 'test', 'state': 'error',
                   'error_message': 'Unable to find suitable node'}
        module = self._run(
            [{'uuid': 'aborted', 'state': 'initial'},
             {'uuid': 'created', 'state': 'initial'}],
            lookups={'aborted': [aborted, aborted,
                                 dict(aborted, state='deleted')]},
            await_instance=True,
            awaits=[self._timeout(), self._timeout(), None],
            dependency_wait=1800, clusterops=[self.FETCHING, []],
            timeouts_spend_clock=True)

        self.assertEqual(
            [('await', 'aborted', 600), ('await', 'aborted', 60),
             ('await', 'created', 600)], self._calls('await'))
        self.assertEqual({'budget': 1800, 'seconds': 60, 'extensions': 1},
                         module.exit_json.call_args[1]['dependency_waited'])

    def test_a_budget_shorter_than_a_slice_is_not_overrun(self):
        """The last slice is what is left, not a full 60 seconds."""
        self._run(
            [self._created()], await_instance=True,
            awaits=[self._timeout(), None], dependency_wait=25,
            clusterops=[self.FETCHING])

        self.assertEqual([('await', 'created', 600), ('await', 'created', 25)],
                         self._calls('await'))

    def test_a_server_which_cannot_answer_is_read_as_no_fetch(self):
        """Against a server too old to list an instance's outstanding
        operations the task fails on await_timeout, which is what it
        would have done without this option at all."""
        module = self._run(
            [self._created()], await_instance=True, awaits=[self._timeout()],
            dependency_wait=1800,
            clusterops=[sf_instance.apiclient.IncapableException('too old')],
            expect_failure=True)

        self.assertEqual([('await', 'created', 600)], self._calls('await'))
        self.assertEqual(
            'Waiting for instance failed: not created within',
            module.fail_json.call_args[1]['msg'])
        self.assertIn('so not extending the await',
                      '\n'.join(module.fail_json.call_args[1]['log']))

    def test_a_listing_entry_which_is_not_a_dict_names_no_fetch(self):
        """A surprising payload cannot answer the question either, so it
        is read as no fetch rather than failing the task on the shape."""
        module = self._run(
            [self._created()], await_instance=True, awaits=[self._timeout()],
            dependency_wait=1800, clusterops=[['artifact_fetch_op', None]],
            expect_failure=True)

        self.assertEqual([('await', 'created', 600)], self._calls('await'))
        self.assertEqual(
            'Waiting for instance failed: not created within',
            module.fail_json.call_args[1]['msg'])

    def test_an_instance_which_will_never_be_ready_is_not_extended(self):
        """A fetch can be outstanding while the instance is already in an
        error state. That is a failure, not a slow image, and the client
        raises something other than a timeout for it."""
        failure = sf_instance.apiclient.InstanceWillNeverBeReady(
            'failed to start')
        module = self._run(
            [self._created()], await_instance=True, awaits=[failure],
            dependency_wait=1800, clusterops=[self.FETCHING],
            expect_failure=True)

        self.assertEqual([], self._calls('clusterops'))
        self.assertEqual('Waiting for instance failed: failed to start',
                         module.fail_json.call_args[1]['msg'])


class SfInstanceDeadRecordReplacementTestCase(base.ShakenFistTestCase):
    """Replacing a dead record clears it off its name first.

    The other half of issue 4814. A dead record does not come off its
    name the way a live instance does: the server's delete of an instance
    in an -error state ends in state error rather than deleted, and a
    delete sent while that one is still queued cancels it and needs a
    third. _await_record_gone() is the sequence which handles that, and
    the capacity wait already used it for the record a refused create
    leaves behind, so the replacement uses it too rather than the plain
    _delete_and_wait() a live instance gets.
    """

    PARAMS = dict(SfInstanceCreateBudgetTestCase.PARAMS)

    DISK_SPEC = [{'base': 'cirros', 'bus': None, 'size': 8, 'type': 'disk'}]

    def _existing(self, state, uuid='dead', cpus=1):
        return {
            'uuid': uuid,
            'name': 'test',
            'cpus': cpus,
            'memory': 1024,
            'namespace': 'ns',
            'interfaces': [],
            'disk_spec': self.DISK_SPEC,
            'state': state,
        }

    def _run(self, lookups, identify_by_uuid=False, expect_failure=False):
        """Run a state: present task against a scripted client.

        lookups maps an instance reference to the outcomes of successive
        get_instance() calls for it; the last repeats. Every client call
        is recorded in order in self.calls. The clock only moves when the
        code under test sleeps, so a 180 second deletion bound costs no
        real time.
        """
        params = dict(self.PARAMS)
        params['await'] = False
        params['await_placement'] = False
        params['await_timeout'] = 600
        params['capacity_wait'] = 0
        if identify_by_uuid:
            params['uuid'] = 'dead'

        module = mock.MagicMock()
        module.params = params
        module.check_mode = False
        module.exit_json.side_effect = _Succeeded
        module.fail_json.side_effect = _Failed

        clock = _FakeClock()
        calls = []
        lookups = {ref: list(outcomes)
                   for ref, outcomes in lookups.items()}
        lookups.setdefault(
            'created', [{'uuid': 'created', 'name': 'test',
                         'state': 'created'}])

        def get_instance(ref, namespace=None):
            calls.append(('get', ref, namespace))
            responses = lookups[ref]
            value = responses.pop(0) if len(responses) > 1 else responses[0]
            if isinstance(value, Exception):
                raise value
            return value

        def create_instance(*args, timeout=None, **kwargs):
            calls.append(('create', args[0]))
            return {'uuid': 'created', 'name': 'test', 'state': 'initial'}

        def delete_instance(ref, **kwargs):
            calls.append(('delete', ref, kwargs))

        client = mock.MagicMock()
        client.create_instance = mock.create_autospec(
            create_instance, side_effect=create_instance)
        client.get_instance.side_effect = get_instance
        client.delete_instance.side_effect = delete_instance

        with mock.patch.object(
                sf_instance, 'AnsibleModule', return_value=module), \
                mock.patch.object(
                    sf_instance, 'make_client', return_value=client), \
                mock.patch.object(
                    sf_instance.time, 'monotonic',
                    side_effect=clock.monotonic), \
                mock.patch.object(
                    sf_instance.time, 'sleep', clock.sleep), \
                mock.patch.object(sf_instance, '_sleep', clock.sleep):
            self.assertRaises(
                _Failed if expect_failure else _Succeeded,
                sf_instance.run_module)

        self.module = module
        self.calls = calls
        self.clock = clock
        return module

    def _calls(self, kind):
        return [c for c in self.calls if c[0] == kind]

    def test_an_errored_record_is_acknowledged_then_recreated(self):
        # The signature from the issue: the task's spec matches the
        # record exactly, and the record is in state error. It is deleted
        # by uuid, followed to deleted, and the name reused.
        dead = self._existing('error')
        module = self._run({
            'test': [dead],
            'dead': [dead, {'uuid': 'dead', 'state': 'deleted'}],
        })

        self.assertEqual([
            ('get', 'test', 'ns'),
            ('get', 'dead', 'ns'),
            ('delete', 'dead', {'async_request': True}),
            ('get', 'dead', None),
            ('create', 'test'),
            ('get', 'created', None),
        ], self.calls)
        self.assertTrue(module.exit_json.call_args[1]['changed'])
        self.assertIn('Deleting the errored instance dead so that its name '
                      'can be reused', module.exit_json.call_args[1]['log'])

    def test_a_transitional_record_is_waited_out_before_the_delete(self):
        # One delete, sent once the server's own has finished: sent into
        # preflight-error it would cancel that delete, take its place,
        # and itself end in error.
        module = self._run({
            'test': [self._existing('preflight-error')],
            'dead': [self._existing('preflight-error'),
                     self._existing('error'),
                     {'uuid': 'dead', 'state': 'deleted'}],
        })

        self.assertEqual(
            [('delete', 'dead', {'async_request': True})],
            self._calls('delete'))
        self.assertEqual([('create', 'test')], self._calls('create'))
        self.assertTrue(module.exit_json.call_args[1]['changed'])

    def test_an_already_deleted_record_is_not_deleted_again(self):
        # A deleted record holds no name, so there is nothing to clear:
        # the create goes straight out. Only a uuid lookup finds one.
        module = self._run(
            {'dead': [self._existing('deleted')]}, identify_by_uuid=True)

        self.assertEqual([], self._calls('delete'))
        self.assertEqual([('create', 'test')], self._calls('create'))
        self.assertTrue(module.exit_json.call_args[1]['changed'])

    def test_a_record_which_never_goes_fails_without_creating(self):
        # The name is still held, so a create would either collide or
        # make every lookup by that name ambiguous. Fail instead, within
        # the bound _delete_and_wait() advertises for the live case.
        dead = self._existing('error')
        module = self._run(
            {'test': [dead], 'dead': [dead]}, expect_failure=True)

        self.assertEqual(
            'Deletion of instance for update failed.',
            module.fail_json.call_args[1]['msg'])
        self.assertEqual([], self._calls('create'))
        self.assertEqual(
            sf_instance.RECORD_DELETE_TIMEOUT, self.clock.now)

    def test_a_failed_lookup_while_clearing_fails_as_an_api_error(self):
        # A failed read is not evidence that the record went away, and
        # must not escape run_module() and discard the log.
        dead = self._existing('error')
        module = self._run(
            {'test': [dead],
             'dead': [sf_instance.apiclient.APIException('connection reset')]},
            expect_failure=True)

        self.assertEqual(
            'Instance deletion for update failed: connection reset',
            module.fail_json.call_args[1]['msg'])
        self.assertEqual([], self._calls('create'))

    def test_a_live_instance_still_takes_the_plain_delete_path(self):
        # Unchanged behaviour for the dirtiness this module has always
        # had: a healthy instance whose specification differs is deleted
        # by identifier in its namespace, without waiting for it to
        # settle in an error state first.
        module = self._run({
            'test': [self._existing('created', cpus=4),
                     {'uuid': 'dead', 'state': 'deleted'}],
        })

        self.assertEqual(
            [('delete', 'test', {'namespace': 'ns', 'async_request': True})],
            self._calls('delete'))
        self.assertEqual([('create', 'test')], self._calls('create'))
        self.assertTrue(module.exit_json.call_args[1]['changed'])
