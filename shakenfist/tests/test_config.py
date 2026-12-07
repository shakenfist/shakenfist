import json
import os
import re
from unittest import mock

from pydantic import SecretStr

from shakenfist.config import SECRET_CONFIG_KEY_RE
from shakenfist.config import SFConfig
from shakenfist.config import UNCONFIGURED_AUTH_SECRET_SEED
from shakenfist.config import _exportable_cluster_config_key
from shakenfist.config import config_value_rejection
from shakenfist.config import load_cluster_config
from shakenfist.config import verify_config
from shakenfist.tests import base
from shakenfist.util import vdi_tokens


class ConfigTestCase(base.ShakenFistTestCase):
    @mock.patch('socket.getfqdn', return_value='a.b.com')
    def test_hostname(self, mock_fqdn):
        conf = SFConfig()
        mock_fqdn.assert_called()
        self.assertEqual('a.b.com', str(conf.NODE_NAME))

    @mock.patch.dict('os.environ', {'SHAKENFIST_STORAGE_PATH': 'foo'})
    def test_string_override(self):
        conf = SFConfig()
        self.assertTrue(isinstance(conf.STORAGE_PATH, str))
        self.assertEqual('foo', conf.STORAGE_PATH)

    @mock.patch.dict('os.environ', {'SHAKENFIST_CPU_OVERCOMMIT_RATIO': '1'})
    def test_int_override(self):
        conf = SFConfig()
        self.assertTrue(isinstance(conf.CPU_OVERCOMMIT_RATIO, float))
        self.assertEqual(1, conf.CPU_OVERCOMMIT_RATIO)

    @mock.patch.dict('os.environ',
                     {'SHAKENFIST_NODE_RAM_RESERVATION_GB': '4.0'})
    def test_float_override(self):
        conf = SFConfig()
        self.assertTrue(isinstance(conf.NODE_RAM_RESERVATION_GB, float))
        self.assertEqual(4.0, conf.NODE_RAM_RESERVATION_GB)

    @mock.patch.dict('os.environ',
                     {'SHAKENFIST_NODE_RAM_RESERVATION_GB': 'banana'})
    def test_bogus_override(self):
        self.assertRaises(ValueError, SFConfig)

    @mock.patch.dict('os.environ')
    def test_validation_mode_defaults_to_enforce(self):
        # Decision D16 of PLAN-api-input-validation: enforcement is the
        # default rather than an operator opt-in, because leaving it at
        # 'warn' would mean the defect class stays open in every
        # deployment while the machinery to close it sits unused.
        # Asserted here rather than only in the plan, so a well meant
        # revert to the safer looking value has to argue with a test.
        #
        # The override is removed first: this asserts the default, and
        # a developer who happens to run the suite with the setting
        # exported would otherwise be testing their shell.
        os.environ.pop('SHAKENFIST_API_VALIDATION_MODE', None)

        self.assertEqual('enforce', SFConfig().API_VALIDATION_MODE)

    @mock.patch.dict('os.environ',
                     {'SHAKENFIST_API_VALIDATION_MODE': 'enforced'})
    def test_bogus_validation_mode_fails_at_load(self):
        # A typo silently meaning something other than what the
        # operator wrote is no signal anything is wrong, so anything
        # other than the three literals must refuse to load. This is
        # the rollback path's safety net: an operator reaching for
        # 'warn' in an incident must not get enforcement because they
        # typed 'Warn'.
        self.assertRaises(ValueError, SFConfig)

    @mock.patch.dict('os.environ',
                     {'SHAKENFIST_API_VALIDATION_MODE': 'warn'})
    def test_valid_validation_mode_loads(self):
        # 'warn' rather than 'enforce', so this cannot pass by
        # accidentally reading the default back.
        self.assertEqual('warn', SFConfig().API_VALIDATION_MODE)


class AgentOperationAttemptCapTestCase(base.ShakenFistTestCase):
    """AGENT_OPERATION_MAX_ATTEMPTS below 1 must refuse to load.

    Zero makes "attempts >= cap" true on the very first check, which
    disables retry entirely while reporting "after 1 attempts" as the
    expiry reason -- indistinguishable in the logs from a working
    configuration.
    """

    @mock.patch.dict('os.environ',
                     {'SHAKENFIST_AGENT_OPERATION_MAX_ATTEMPTS': '0'})
    def test_zero_attempts_is_refused(self):
        self.assertRaises(ValueError, SFConfig)

    @mock.patch.dict('os.environ',
                     {'SHAKENFIST_AGENT_OPERATION_MAX_ATTEMPTS': '-1'})
    def test_a_negative_cap_is_refused(self):
        self.assertRaises(ValueError, SFConfig)

    @mock.patch.dict('os.environ',
                     {'SHAKENFIST_AGENT_OPERATION_MAX_ATTEMPTS': '1'})
    def test_one_attempt_loads(self):
        # One attempt and no retries is a legitimate choice, and is the
        # smallest value which still dispatches the operation.
        self.assertEqual(1, SFConfig().AGENT_OPERATION_MAX_ATTEMPTS)


class MaintainHealthCheckBudgetTestCase(base.ShakenFistTestCase):
    """MAINTAIN_HEALTH_CHECK_BUDGET_SECONDS below zero must refuse to load.

    Zero means "no bound", which the pass checks for before comparing
    against the budget, so it is a legitimate value. A negative value is
    truthy and makes "health_seconds >= budget" true on the very first
    network of every pass, which defers every network forever -- no
    health checks, no rebuilds, no mesh repairs and no routed address
    routes restored -- while the daemon runs and logs passes. The
    deferral node event does name the negative budget, so the state is
    diagnosable once it is running; what the bound is for is that
    nothing refuses the value where an operator sets it.
    """

    @mock.patch.dict(
        'os.environ',
        {'SHAKENFIST_MAINTAIN_HEALTH_CHECK_BUDGET_SECONDS': '-1'})
    def test_a_negative_budget_is_refused(self):
        self.assertRaises(ValueError, SFConfig)

    @mock.patch.dict(
        'os.environ',
        {'SHAKENFIST_MAINTAIN_HEALTH_CHECK_BUDGET_SECONDS': '-0.5'})
    def test_a_small_negative_budget_is_refused_too(self):
        # The field is a float, so the bound has to hold for a value
        # which would round to zero as an int.
        self.assertRaises(ValueError, SFConfig)

    @mock.patch.dict(
        'os.environ',
        {'SHAKENFIST_MAINTAIN_HEALTH_CHECK_BUDGET_SECONDS': '0'})
    def test_zero_loads_because_it_disables_the_bound(self):
        self.assertEqual(
            0, SFConfig().MAINTAIN_HEALTH_CHECK_BUDGET_SECONDS)

    @mock.patch.dict(
        'os.environ',
        {'SHAKENFIST_MAINTAIN_HEALTH_CHECK_BUDGET_SECONDS': '0.001'})
    def test_a_tiny_positive_budget_loads(self):
        # Safe where a negative value is not, because the first network
        # of a pass is checked before the budget is consulted.
        self.assertEqual(
            0.001, SFConfig().MAINTAIN_HEALTH_CHECK_BUDGET_SECONDS)


class KerbsideTokenDurationTestCase(base.ShakenFistTestCase):
    """KERBSIDE_TOKEN_DURATION must be a positive number of seconds."""

    @mock.patch.dict('os.environ',
                     {'SHAKENFIST_KERBSIDE_TOKEN_DURATION': '0'})
    def test_zero_duration_is_refused(self):
        self.assertRaises(ValueError, SFConfig)

    @mock.patch.dict('os.environ',
                     {'SHAKENFIST_KERBSIDE_TOKEN_DURATION': '-5'})
    def test_negative_duration_is_refused(self):
        self.assertRaises(ValueError, SFConfig)

    @mock.patch.dict('os.environ',
                     {'SHAKENFIST_KERBSIDE_TOKEN_DURATION': '300'})
    def test_default_duration_loads(self):
        self.assertEqual(300, SFConfig().KERBSIDE_TOKEN_DURATION)


class DiscoverySettingBoundsTestCase(base.ShakenFistTestCase):
    """Neither discovery setting may be zero.

    Zero reads as "no limit" to anybody setting it, and means the
    opposite here: a zero byte cap refuses every document on its first
    chunk, and a zero timeout fails every connect and expires the body
    deadline before the first read. Both break discovery cluster wide
    with a message which blames the provider, so they are refused at
    load where the operator can still see what they typed.
    """

    @mock.patch.dict(
        'os.environ',
        {'SHAKENFIST_FEDERATION_DISCOVERY_FETCH_TIMEOUT_SECONDS': '0'})
    def test_a_zero_fetch_timeout_is_refused(self):
        self.assertRaises(ValueError, SFConfig)

    @mock.patch.dict(
        'os.environ',
        {'SHAKENFIST_FEDERATION_DISCOVERY_FETCH_TIMEOUT_SECONDS': '-1'})
    def test_a_negative_fetch_timeout_is_refused(self):
        self.assertRaises(ValueError, SFConfig)

    @mock.patch.dict(
        'os.environ', {'SHAKENFIST_FEDERATION_DISCOVERY_MAX_BYTES': '0'})
    def test_a_zero_byte_cap_is_refused(self):
        self.assertRaises(ValueError, SFConfig)

    @mock.patch.dict(
        'os.environ', {'SHAKENFIST_FEDERATION_DISCOVERY_MAX_BYTES': '-1'})
    def test_a_negative_byte_cap_is_refused(self):
        self.assertRaises(ValueError, SFConfig)

    @mock.patch.dict(
        'os.environ',
        {'SHAKENFIST_FEDERATION_DISCOVERY_FETCH_TIMEOUT_SECONDS': '1',
         'SHAKENFIST_FEDERATION_DISCOVERY_MAX_BYTES': '1024'})
    def test_the_smallest_usable_values_load(self):
        config = SFConfig()
        self.assertEqual(
            1, config.FEDERATION_DISCOVERY_FETCH_TIMEOUT_SECONDS)
        self.assertEqual(1024, config.FEDERATION_DISCOVERY_MAX_BYTES)


class LoginCredentialCapBoundsTestCase(base.ShakenFistTestCase):
    """The human login credential cap may not be zero or negative.

    A cap of zero refuses every login on a cluster which has a
    matching mapping rule at all, which is not how anybody would
    choose to turn human login off -- removing the rules, or the
    issuer's client identifier, is. Refused at load where the operator
    can still see what they typed.
    """

    @mock.patch.dict(
        'os.environ',
        {'SHAKENFIST_FEDERATION_MAX_LOGIN_CREDENTIALS': '0'})
    def test_a_zero_cap_is_refused(self):
        self.assertRaises(ValueError, SFConfig)

    @mock.patch.dict(
        'os.environ',
        {'SHAKENFIST_FEDERATION_MAX_LOGIN_CREDENTIALS': '-1'})
    def test_a_negative_cap_is_refused(self):
        self.assertRaises(ValueError, SFConfig)

    def test_the_default_bounds_the_work_one_token_commands(self):
        # Eight keys in eight namespaces is the largest credential set
        # measured in use, so the default is twice that and no more:
        # each credential costs a bcrypt hash.
        self.assertEqual(16, SFConfig().FEDERATION_MAX_LOGIN_CREDENTIALS)


class SecretConfigFieldTestCase(base.ShakenFistTestCase):
    """The three configuration values which carry credentials.

    Two of them -- AUTH_SECRET_SEED and MARIADB_PASSWORD -- were logged
    verbatim by the sf-queues startup banner and shipped to Loki for as
    long as they were plain strings. SecretStr is the half of that fix
    which travels with the value instead of living at one log site.
    """

    SECRET_FIELDS = ['AUTH_SECRET_SEED', 'MARIADB_PASSWORD',
                     'LOKI_AUTH_HEADER']

    def test_secret_fields_are_secretstr(self):
        conf = SFConfig()
        for name in self.SECRET_FIELDS:
            self.assertIsInstance(getattr(conf, name), SecretStr, name)

    @mock.patch.dict('os.environ',
                     {'SHAKENFIST_AUTH_SECRET_SEED': 'a-real-seed',
                      'SHAKENFIST_MARIADB_PASSWORD': 'a-real-password'})
    def test_secret_values_do_not_render(self):
        conf = SFConfig()

        # The value survives, reachable only through get_secret_value().
        self.assertEqual(
            'a-real-seed', conf.AUTH_SECRET_SEED.get_secret_value())
        self.assertEqual(
            'a-real-password', conf.MARIADB_PASSWORD.get_secret_value())

        # None of the ways a value ordinarily reaches a log line produce
        # it. The f-string is the one which actually leaked.
        for field in [conf.AUTH_SECRET_SEED, conf.MARIADB_PASSWORD]:
            secret = field.get_secret_value()
            self.assertNotIn(secret, str(field))
            self.assertNotIn(secret, repr(field))
            self.assertNotIn(secret, f'{field}')
            self.assertNotIn(secret, '%s' % field)

        # Nor through a whole-model dump, which is how both the startup
        # banner and _config_failure() reach every field at once.
        self.assertNotIn('a-real-seed', str(conf.model_dump()))
        self.assertNotIn('a-real-password', str(conf.model_dump()))

    @mock.patch.dict('os.environ', {'SHAKENFIST_LOKI_AUTH_HEADER': ''})
    def test_empty_secret_is_falsey(self):
        # logship_drainer tests emptiness to decide whether to send the
        # header at all. SecretStr implements __len__ so that keeps
        # working -- but if it ever stopped, an unconfigured cluster
        # would start sending a masked Authorization header on every
        # push.
        conf = SFConfig()
        self.assertFalse(conf.LOKI_AUTH_HEADER)

    @mock.patch.dict(
        'os.environ',
        {'SHAKENFIST_AUTH_SECRET_SEED': UNCONFIGURED_AUTH_SECRET_SEED})
    def test_unconfigured_seed_is_still_refused(self):
        # The environment is pinned rather than inherited. SFConfig
        # reads SHAKENFIST_* from os.environ, and importing
        # shakenfist.config runs load_cluster_config(), which pushes
        # every cluster_config row into the environment on any host
        # which can reach a database tier. On such a host the seed is
        # already configured and this test -- the most important one in
        # the phase -- would fail for a reason that has nothing to do
        # with the code under test.
        #
        # The regression this phase was most likely to introduce.
        # SecretStr('x') == 'x' is False, so comparing the field against
        # the sentinel directly makes this check unsatisfiable, and a
        # cluster would sign every token in its zone with the value
        # shipped in config.py.
        conf = SFConfig()
        self.assertEqual(
            UNCONFIGURED_AUTH_SECRET_SEED,
            conf.AUTH_SECRET_SEED.get_secret_value())

        with mock.patch('shakenfist.config.config', conf):
            self.assertRaises(SystemExit, verify_config)

            # ...and it is the seed being complained about, rather than
            # some unrelated validation failure passing by coincidence.
            verify_config(skip_auth_seed=True)

    @mock.patch.dict('os.environ',
                     {'SHAKENFIST_AUTH_SECRET_SEED': 'configured-properly'})
    def test_configured_seed_passes(self):
        conf = SFConfig()
        with mock.patch('shakenfist.config.config', conf):
            verify_config()

    @mock.patch.dict(
        'os.environ',
        {'SHAKENFIST_AUTH_SECRET_SEED': UNCONFIGURED_AUTH_SECRET_SEED})
    def test_the_sentinel_never_equals_the_wrapper(self):
        # A guard on the mistake itself, independent of how
        # verify_config() happens to be written: the wrapper never
        # equals the bare sentinel, so any future code comparing them
        # directly is wrong. Pinned to the sentinel for the same reason
        # as the test above, so that it is the sentinel comparison being
        # tested and not whatever seed the host happens to carry.
        conf = SFConfig()
        self.assertNotEqual(
            UNCONFIGURED_AUTH_SECRET_SEED, conf.AUTH_SECRET_SEED)


class ConfigValueRejectionTestCase(base.ShakenFistTestCase):
    """A cluster_config value SFConfig would refuse must be refusable.

    load_cluster_config() exports every declared row into os.environ
    and ``config = SFConfig()`` is built from it at import time, so a
    stored value which violates a field's constraint does not degrade
    one feature -- it stops every daemon, and sf-ctl with them,
    including the unset-config which would remove the row (#5183).
    sf-ctl set-config asks this before it writes.
    """

    def test_an_in_range_value_is_accepted(self):
        self.assertIsNone(
            config_value_rejection('AGENT_OPERATION_MAX_ATTEMPTS', 3))

    def test_a_boundary_value_is_accepted(self):
        # ge=0, so zero is a legitimate setting and must not be caught
        # by a check written as "anything falsey looks wrong".
        self.assertIsNone(config_value_rejection(
            'FEDERATION_JWKS_ROTATION_COOLDOWN_SECONDS', 0))

    def test_a_value_below_a_bound_names_the_constraint(self):
        rejection = config_value_rejection(
            'AGENT_OPERATION_MAX_ATTEMPTS', 0)
        self.assertIsNotNone(rejection)
        self.assertIn('greater than or equal to 1', rejection)

    def test_a_value_above_a_bound_names_the_constraint(self):
        rejection = config_value_rejection('DELETED_OBJECT_BATCH_SIZE', 1001)
        self.assertIsNotNone(rejection)
        self.assertIn('less than or equal to 1000', rejection)

    def test_a_value_outside_a_literal_names_the_choices(self):
        rejection = config_value_rejection('API_VALIDATION_MODE', 'warned')
        self.assertIsNotNone(rejection)
        self.assertIn("'off', 'warn' or 'enforce'", rejection)

    def test_the_rejection_does_not_quote_the_value(self):
        # The caller prints this, and the value may be a credential --
        # which is the whole point of set-config --value-from-stdin.
        rejection = config_value_rejection(
            'AGENT_OPERATION_MAX_ATTEMPTS', 'sekrit')
        self.assertIsNotNone(rejection)
        self.assertNotIn('sekrit', rejection)

    def test_an_undeclared_name_has_nothing_to_check(self):
        # Deliberate, not an oversight: cluster_config is also a
        # general key/value store, and set-config is how a row is
        # seeded before the code which reads it ships.
        self.assertIsNone(config_value_rejection('NOT_A_DECLARED_FIELD', 0))
        self.assertIsNone(
            config_value_rejection('KERBSIDE_JWT_SIGNING_KEY', '{}'))

    def test_a_lowercase_name_gets_the_same_answer(self):
        # pydantic-settings matches the environment case-insensitively,
        # so a lower-case row sets the same field and bricks the
        # cluster just as well (#4702).
        self.assertIsNotNone(
            config_value_rejection('agent_operation_max_attempts', 0))

    def test_the_candidate_is_validated_as_the_exported_string(self):
        # set-config coerces an all-digit value to an int, and
        # load_cluster_config() then exports str() of it, which
        # pydantic reads back into a str field quite happily. Checking
        # the Python object instead would refuse a NODE_NAME of 12345,
        # which works today.
        self.assertIsNone(config_value_rejection('NODE_NAME', 12345))

    def test_every_bounded_field_is_covered(self):
        # The hazard is not specific to a field: it is reachable for
        # every bound in SFConfig, and a field which grows one later
        # must be refused without anybody remembering this test. So
        # walk the declared constraints rather than listing names.
        checked = 0
        for name, field in SFConfig.model_fields.items():
            if field.annotation not in (int, float):
                continue
            for constraint in field.metadata:
                offending = None
                if hasattr(constraint, 'ge'):
                    offending = constraint.ge - 1
                elif hasattr(constraint, 'gt'):
                    offending = constraint.gt
                elif hasattr(constraint, 'le'):
                    offending = constraint.le + 1
                elif hasattr(constraint, 'lt'):
                    offending = constraint.lt
                if offending is None:
                    continue
                checked += 1
                self.assertIsNotNone(
                    config_value_rejection(name, offending),
                    '%s accepts %s, which SFConfig would refuse at the '
                    'next process start' % (name, offending))

        # A floor rather than an exact count: the point is that the
        # walk found the bounds, so a refactor which silently stopped
        # discovering them fails here.
        self.assertGreater(checked, 10)


class ClusterConfigExportFilterTestCase(base.ShakenFistTestCase):
    """load_cluster_config() must not export undeclared secrets.

    cluster_config is a general cluster-wide key/value store as well as
    the backing store for SFConfig fields, and KERBSIDE_JWT_SIGNING_KEY
    keeps an unencrypted Ed25519 private PEM in it. Exporting every row
    put that private key in the environment of every daemon on every
    node, and in every child privexec spawns, where it is readable from
    /proc/<pid>/environ -- enough to forge a console token for any
    instance in the cluster.
    """

    def test_declared_secret_field_is_exportable(self):
        # AUTH_SECRET_SEED matches SECRET_CONFIG_KEY_RE via _SEED$ but
        # is a declared field which SFConfig reads from the
        # environment. If the filter ever stops exporting it, every
        # daemon in the cluster falls back to the unconfigured
        # sentinel. This is the trap a "never export a secret" filter
        # walks into.
        self.assertTrue(SECRET_CONFIG_KEY_RE.search('AUTH_SECRET_SEED'))
        self.assertIn('AUTH_SECRET_SEED', SFConfig.model_fields)
        self.assertTrue(_exportable_cluster_config_key('AUTH_SECRET_SEED'))

    def test_undeclared_secret_row_is_not_exportable(self):
        self.assertTrue(
            SECRET_CONFIG_KEY_RE.search('KERBSIDE_JWT_SIGNING_KEY'))
        self.assertNotIn('KERBSIDE_JWT_SIGNING_KEY', SFConfig.model_fields)
        self.assertFalse(
            _exportable_cluster_config_key('KERBSIDE_JWT_SIGNING_KEY'))

    def test_ordinary_undeclared_row_is_exportable(self):
        # A row which is not a declared field and does not look like a
        # secret is still exported. cluster_config carries options
        # which do not exist as fields yet, and a new option must reach
        # a daemon without a code change.
        self.assertIsNone(SECRET_CONFIG_KEY_RE.search('SOME_FUTURE_OPTION'))
        self.assertNotIn('SOME_FUTURE_OPTION', SFConfig.model_fields)
        self.assertTrue(_exportable_cluster_config_key('SOME_FUTURE_OPTION'))

    def test_lowercase_rows_get_the_same_answers(self):
        # pydantic-settings reads the environment case-insensitively,
        # so a lowercase cluster_config row is live configuration. For
        # as long as the filter matched uppercase names only, a
        # lowercase secret-named row was exported into every daemon
        # environment (#4702) -- and fixing the pattern alone would
        # have withheld a lowercase declared field instead, breaking
        # authentication for a cluster whose seed row happened to be
        # lowercase. All three cases above must hold for lowercase
        # names too.
        self.assertTrue(_exportable_cluster_config_key('auth_secret_seed'))
        self.assertFalse(
            _exportable_cluster_config_key('kerbside_jwt_signing_key'))
        self.assertTrue(_exportable_cluster_config_key('some_future_option'))

    def test_every_declared_field_name_is_uppercase(self):
        # The filter's declared-field test normalises the row name to
        # uppercase before looking it up in SFConfig.model_fields. That
        # normalisation is only total while every field name is
        # uppercase: a mixed-case field would be unreachable by the
        # lookup, and its rows silently withheld whenever the name also
        # looked secret.
        for name in SFConfig.model_fields:
            self.assertEqual(name.upper(), name)

    @mock.patch.dict(
        'os.environ', {'SHAKENFIST_MARIADB_HOST': 'db.example.com'},
        clear=True)
    @mock.patch('sqlalchemy.create_engine')
    def test_direct_branch_exports_the_canonical_name(
            self, mock_create_engine):
        conn = mock.MagicMock()
        conn.__enter__.return_value = conn
        conn.execute.return_value.fetchall.return_value = [
            ('kerbside_url', json.dumps('https://kerbside.example.com')),
            ('kerbside_jwt_signing_key', json.dumps(
                {'active_kid': 'deadbeef',
                 'keys': [{'kid': 'deadbeef',
                           'private_pem': 'THE-PRIVATE-PEM'}]})),
        ]
        mock_create_engine.return_value.connect.return_value = conn

        load_cluster_config()

        # Exported under the spelling SFConfig declares, not as written.
        self.assertEqual(
            'https://kerbside.example.com',
            os.environ.get('SHAKENFIST_KERBSIDE_URL'))
        self.assertNotIn('SHAKENFIST_kerbside_url', os.environ)
        self.assertNotIn(
            'THE-PRIVATE-PEM', ''.join(os.environ.values()))

    @mock.patch.dict(
        'os.environ',
        {'SHAKENFIST_MARIADB_GATEWAY_HOSTS': '10.0.0.1'}, clear=True)
    @mock.patch('shakenfist.util.grpc_channel.make_database_channel')
    @mock.patch('shakenfist.protos.database_pb2_grpc.DatabaseServiceStub')
    def test_grpc_branch_exports_the_canonical_name(
            self, mock_stub, mock_channel):
        entries = [
            mock.Mock(key_name='kerbside_url',
                      value_json=json.dumps('https://kerbside.example.com')),
            mock.Mock(key_name='kerbside_jwt_signing_key',
                      value_json=json.dumps(
                          {'active_kid': 'deadbeef',
                           'keys': [{'kid': 'deadbeef',
                                     'private_pem': 'THE-PRIVATE-PEM'}]})),
        ]
        mock_stub.return_value.GetClusterConfig.return_value = mock.Mock(
            entries=entries)

        load_cluster_config()

        self.assertEqual(
            'https://kerbside.example.com',
            os.environ.get('SHAKENFIST_KERBSIDE_URL'))
        self.assertNotIn('SHAKENFIST_kerbside_url', os.environ)
        self.assertNotIn(
            'THE-PRIVATE-PEM', ''.join(os.environ.values()))

    @mock.patch.dict(
        'os.environ', {'SHAKENFIST_MARIADB_HOST': 'db.example.com'},
        clear=True)
    @mock.patch('sqlalchemy.create_engine')
    def test_direct_branch_applies_the_filter(self, mock_create_engine):
        conn = mock.MagicMock()
        conn.__enter__.return_value = conn
        conn.execute.return_value.fetchall.return_value = [
            ('AUTH_SECRET_SEED', json.dumps('a-real-seed')),
            ('KERBSIDE_JWT_SIGNING_KEY', json.dumps(
                {'active_kid': 'deadbeef',
                 'keys': [{'kid': 'deadbeef',
                           'private_pem': 'THE-PRIVATE-PEM'}]})),
            ('KERBSIDE_URL', json.dumps('https://kerbside.example.com')),
            ('SOME_FUTURE_OPTION', json.dumps('a-value')),
        ]
        mock_create_engine.return_value.connect.return_value = conn

        load_cluster_config()

        self.assertEqual(
            'a-real-seed', os.environ.get('SHAKENFIST_AUTH_SECRET_SEED'))
        self.assertEqual(
            'https://kerbside.example.com',
            os.environ.get('SHAKENFIST_KERBSIDE_URL'))
        self.assertEqual(
            'a-value', os.environ.get('SHAKENFIST_SOME_FUTURE_OPTION'))
        self.assertNotIn(
            'SHAKENFIST_KERBSIDE_JWT_SIGNING_KEY', os.environ)
        # Belt and braces: the private material is not anywhere in the
        # environment under any name.
        self.assertNotIn(
            'THE-PRIVATE-PEM', ''.join(os.environ.values()))

    @mock.patch.dict(
        'os.environ',
        {'SHAKENFIST_MARIADB_GATEWAY_HOSTS': '10.0.0.1'}, clear=True)
    @mock.patch('shakenfist.util.grpc_channel.make_database_channel')
    @mock.patch('shakenfist.protos.database_pb2_grpc.DatabaseServiceStub')
    def test_grpc_branch_applies_the_filter(self, mock_stub, mock_channel):
        entries = [
            mock.Mock(key_name='AUTH_SECRET_SEED',
                      value_json=json.dumps('a-real-seed')),
            mock.Mock(key_name='KERBSIDE_JWT_SIGNING_KEY',
                      value_json=json.dumps(
                          {'active_kid': 'deadbeef',
                           'keys': [{'kid': 'deadbeef',
                                     'private_pem': 'THE-PRIVATE-PEM'}]})),
            mock.Mock(key_name='SOME_FUTURE_OPTION',
                      value_json=json.dumps('a-value')),
        ]
        mock_stub.return_value.GetClusterConfig.return_value = mock.Mock(
            entries=entries)

        load_cluster_config()

        self.assertEqual(
            'a-real-seed', os.environ.get('SHAKENFIST_AUTH_SECRET_SEED'))
        self.assertEqual(
            'a-value', os.environ.get('SHAKENFIST_SOME_FUTURE_OPTION'))
        self.assertNotIn(
            'SHAKENFIST_KERBSIDE_JWT_SIGNING_KEY', os.environ)
        self.assertNotIn(
            'THE-PRIVATE-PEM', ''.join(os.environ.values()))

    def test_the_signing_key_is_still_readable_from_the_database(self):
        # The filter removes an environment copy, not the value. Its
        # only reader goes to the database for it, and
        # mariadb.get_cluster_config_value() does not consult os.environ
        # for the row's value.
        material = {'active_kid': 'deadbeef',
                    'keys': [{'kid': 'deadbeef',
                              'private_pem': 'THE-PRIVATE-PEM'}]}
        with mock.patch('shakenfist.mariadb.get_cluster_config_value',
                        return_value=material):
            self.assertEqual(material, vdi_tokens.get_signing_material())


class PlaintextUrlDefaultTestCase(base.ShakenFistTestCase):
    """No shipped default fetches over plaintext HTTP (issue 4970).

    The Cirros defaults were the last ones which did, and a Cirros
    image becomes a bootable guest disk. The published digest arrives
    by the same route as the image it describes, so checking it catches
    corruption and a wrong file being served, not substitution: only
    the transport distinguishes the mirror from whoever is between us
    and it.

    The sweep is the point of this test rather than the three
    assertions below it. A new option whose default names a URL is
    exactly where this reappears, so the sweep fails that option
    rather than waiting for somebody to notice it in review.
    """

    # Nothing legitimately defaults to plaintext today. An option which
    # genuinely has to -- one naming a link-local endpoint which cannot
    # hold a certificate, say -- belongs here with the reason, so that
    # adding it is a deliberate act.
    PLAINTEXT_ALLOWED: set = set()

    def test_no_url_option_defaults_to_http(self):
        offenders = []
        for name, field in SFConfig.model_fields.items():
            default = field.default
            if isinstance(default, str):
                # Which is what a URL default is written as: pydantic
                # does not validate defaults, so an AnyHttpUrl option's
                # default is the literal string in config.py.
                text = default
            elif hasattr(default, 'scheme') and hasattr(default, 'host'):
                # A default written as a constructed URL object.
                text = str(default)
            else:
                continue

            if (text.startswith('http://')
                    and name not in self.PLAINTEXT_ALLOWED):
                offenders.append('%s = %s' % (name, text))

        self.assertEqual(
            [], offenders,
            'these configuration defaults fetch over plaintext HTTP: %s'
            % ', '.join(offenders))

    @mock.patch.dict('os.environ')
    def test_the_cirros_defaults_are_https(self):
        # The overrides are removed first: this asserts the shipped
        # defaults, and a developer running the suite with one exported
        # would otherwise be testing their shell.
        for option in ['DOWNLOAD_URL_CIRROS', 'CHECKSUM_URL_CIRROS',
                       'LISTING_URL_CIRROS']:
            os.environ.pop('SHAKENFIST_%s' % option, None)

        config = SFConfig()
        self.assertEqual(
            'https://download.cirros-cloud.net/%(vernum)s/'
            'cirros-%(vernum)s-x86_64-disk.img',
            str(config.DOWNLOAD_URL_CIRROS))
        self.assertEqual(
            'https://download.cirros-cloud.net/%(vernum)s/%(digest_file)s',
            str(config.CHECKSUM_URL_CIRROS))
        self.assertEqual(
            'https://download.cirros-cloud.net/',
            str(config.LISTING_URL_CIRROS))

    @mock.patch.dict(
        'os.environ',
        {'SHAKENFIST_DOWNLOAD_URL_CIRROS':
            'http://mirror.example.com/%(vernum)s/disk.img'})
    def test_an_operator_override_is_still_honoured(self):
        # The default moved; the option did not become https only. An
        # operator with an internal plaintext mirror sets it and keeps
        # working.
        self.assertEqual(
            'http://mirror.example.com/%(vernum)s/disk.img',
            str(SFConfig().DOWNLOAD_URL_CIRROS))


class ConfigDocumentationPointerTestCase(base.ShakenFistTestCase):
    """A page a config description sends an operator to has to be there.

    A description is the only text an operator reads before changing an
    option, and a handful of them answer "why is the default this
    number?" by naming a page rather than restating the reasoning. That
    pointer is rendered nowhere, so nothing notices when the page is
    renamed, folded into another one, or deleted -- which is exactly
    what happens to a page whose content came out of a plan that has
    since been retired. The same hazard as a plan pointer in source,
    which tools/check-plan-phase-references.py already covers, for the
    one kind of pointer it does not read.
    """

    #: A documentation path in a description, as the descriptions write
    #: one: repository relative, because that is how a reader of
    #: `sf-ctl show-config` finds it in a checkout.
    DOC_PATH_RE = re.compile(r'docs/[A-Za-z0-9_./-]+\.md')

    def _repo_root(self):
        here = os.path.dirname(os.path.abspath(__file__))
        return os.path.dirname(os.path.dirname(here))

    def _pointers(self):
        found = []
        for name, field in SFConfig.model_fields.items():
            for path in self.DOC_PATH_RE.findall(field.description or ''):
                found.append((name, path))
        return found

    def test_every_page_a_description_names_is_here(self):
        pointers = self._pointers()

        # Vacuity guard: the regular expression has to still match the
        # way descriptions are written. A reworded description which
        # stopped matching would otherwise make this test assert
        # nothing at all.
        self.assertNotEqual([], pointers)

        root = self._repo_root()
        missing = ['%s names %s' % (name, path)
                   for name, path in pointers
                   if not os.path.isfile(os.path.join(root, path))]
        self.assertEqual(
            [], missing,
            'these configuration descriptions send an operator to a page '
            'which is not in the tree: %s' % ', '.join(missing))

    def test_the_progress_timeout_names_where_its_measurement_lives(self):
        # The one pointer which carries a figure rather than context:
        # 30 seconds is a measured value, and the measurement is now
        # only in the tree on the page this description names. Deleting
        # that section leaves a shipped default with no justification
        # anywhere, so it fails here rather than silently.
        field = SFConfig.model_fields[
            'AGENT_OPERATION_DEFAULT_PROGRESS_TIMEOUT']
        paths = self.DOC_PATH_RE.findall(field.description)
        self.assertEqual(1, len(paths))

        with open(os.path.join(self._repo_root(), paths[0])) as f:
            page = f.read()

        # The two figures the default was derived from, and the default
        # itself, as the page states them.
        for figure in ['625 MB in 2.83', '48 of the 50', '30 seconds']:
            self.assertIn(figure, page)
