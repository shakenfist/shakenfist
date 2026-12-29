# Tests for the client/ctl.py CLI module.
#
# This module tests:
# - MigrationStats dataclass methods
# - parse_uuid helper function
# - migration_precheck and migration_postcheck functions
# - Click command argument validation
#
# Note: The ctl module runs verify_config() on import, so we need to mock
# the config module before importing any ctl components.

import json
import sys
from unittest import mock

from click.testing import CliRunner

from shakenfist.tests import base


class _FakeStateNode:
    """A node whose state property round-trips through a setter, so a command
    can read state.value, assign state, then read it back (a MagicMock cannot
    round-trip an assigned string through .value)."""

    def __init__(self, state_value):
        self._state = state_value
        self.events = []

    @property
    def state(self):
        return mock.Mock(value=self._state)

    @state.setter
    def state(self, value):
        self._state = value

    def add_event(self, eventtype, message, **kwargs):
        self.events.append((eventtype, message))


# Create a mock config that satisfies verify_config requirements
class MockConfig:
    STORAGE_PATH = '/tmp/sf-test'
    NODE_NAME = 'test-node'
    NODE_MESH_IP = '10.0.0.1'
    MARIADB_HOST = ''
    MARIADB_GATEWAY_HOSTS = ['192.168.1.1']
    MARIADB_GATEWAY_PORT = 13005


def _import_ctl_module():
    """Import ctl module with config verification bypassed.

    The ctl module runs verify_config() on import, which fails in test
    environments. We need to mock the config module before importing.
    """
    # Remove ctl from sys.modules if it was previously imported
    if 'shakenfist.client.ctl' in sys.modules:
        del sys.modules['shakenfist.client.ctl']

    # Mock sf_config.verify_config to prevent sys.exit()
    with mock.patch.dict('sys.modules', {
        'shakenfist.config': mock.MagicMock(
            config=MockConfig(),
            verify_config=mock.MagicMock()
        )
    }):
        # Now we can safely import the ctl module components we need
        # But this approach won't work because the module is already loaded
        pass

    # Alternative: just use a fresh import with mocked verify_config
    return None


class MigrationStatsTestCase(base.ShakenFistTestCase):
    """Tests for MigrationStats dataclass."""

    @classmethod
    def setUpClass(cls):
        # Patch verify_config before any imports from ctl
        cls.verify_config_patcher = mock.patch(
            'shakenfist.config.verify_config', mock.MagicMock())
        cls.verify_config_patcher.start()

        # Force reimport of ctl module
        if 'shakenfist.client.ctl' in sys.modules:
            del sys.modules['shakenfist.client.ctl']

    @classmethod
    def tearDownClass(cls):
        cls.verify_config_patcher.stop()

    def setUp(self):
        super().setUp()
        # Import after patching
        from shakenfist.client.ctl import MigrationStats
        self.MigrationStats = MigrationStats

    def test_initial_values(self):
        stats = self.MigrationStats()
        self.assertEqual(stats.migrated, 0)
        self.assertEqual(stats.skipped, 0)
        self.assertEqual(stats.errors, 0)
        self.assertEqual(stats.categories, {})
        self.assertEqual(stats.progress_interval, 100)

    def test_add_category(self):
        stats = self.MigrationStats()
        stats.add_category('DISK')
        stats.add_category('BLOB')
        self.assertEqual(stats.categories, {'DISK': 0, 'BLOB': 0})

    def test_record_migrated_without_category(self):
        stats = self.MigrationStats()
        stats.record_migrated()
        stats.record_migrated()
        self.assertEqual(stats.migrated, 2)

    def test_record_migrated_with_category(self):
        stats = self.MigrationStats()
        stats.add_category('DISK')
        stats.record_migrated('DISK')
        stats.record_migrated('DISK')
        self.assertEqual(stats.migrated, 2)
        self.assertEqual(stats.categories['DISK'], 2)

    def test_record_migrated_with_unknown_category(self):
        stats = self.MigrationStats()
        stats.add_category('DISK')
        stats.record_migrated('UNKNOWN')
        self.assertEqual(stats.migrated, 1)
        self.assertEqual(stats.categories['DISK'], 0)

    def test_record_skipped(self):
        stats = self.MigrationStats()
        stats.record_skipped()
        stats.record_skipped()
        self.assertEqual(stats.skipped, 2)

    def test_record_error(self):
        stats = self.MigrationStats()
        with mock.patch('click.echo') as mock_echo:
            stats.record_error('Test error')
            stats.record_error('Another error')
        self.assertEqual(stats.errors, 2)
        self.assertEqual(mock_echo.call_count, 2)

    def test_total_processed(self):
        stats = self.MigrationStats()
        stats.record_migrated()
        stats.record_migrated()
        stats.record_skipped()
        with mock.patch('click.echo'):
            stats.record_error('error')
        self.assertEqual(stats.total_processed, 4)

    def test_should_show_progress_at_interval(self):
        stats = self.MigrationStats(progress_interval=10)
        # Process 10 items
        for _ in range(10):
            stats.record_migrated()
        self.assertTrue(stats.should_show_progress())

    def test_should_show_progress_not_at_interval(self):
        stats = self.MigrationStats(progress_interval=10)
        # Process 5 items
        for _ in range(5):
            stats.record_migrated()
        self.assertFalse(stats.should_show_progress())

    def test_should_show_progress_zero(self):
        stats = self.MigrationStats()
        self.assertFalse(stats.should_show_progress())

    def test_show_progress_at_interval(self):
        stats = self.MigrationStats(progress_interval=10)
        for _ in range(10):
            stats.record_migrated()
        with mock.patch('click.echo') as mock_echo:
            stats.show_progress('objects')
        mock_echo.assert_called_once_with('  ... 10 objects processed')

    def test_show_progress_not_at_interval(self):
        stats = self.MigrationStats(progress_interval=10)
        for _ in range(5):
            stats.record_migrated()
        with mock.patch('click.echo') as mock_echo:
            stats.show_progress('objects')
        mock_echo.assert_not_called()

    def test_print_summary_with_categories(self):
        stats = self.MigrationStats()
        stats.add_category('DISK')
        stats.add_category('BLOB')
        stats.record_migrated('DISK')
        stats.record_migrated('DISK')
        stats.record_migrated('BLOB')
        stats.record_skipped()
        with mock.patch('click.echo'):
            stats.record_error('error')
        with mock.patch('click.echo') as mock_echo:
            stats.print_summary()
        # Should have multiple echo calls for summary
        self.assertGreater(mock_echo.call_count, 0)

    def test_print_summary_without_categories(self):
        stats = self.MigrationStats()
        stats.record_migrated()
        stats.record_skipped()
        with mock.patch('click.echo') as mock_echo:
            stats.print_summary()
        self.assertGreater(mock_echo.call_count, 0)


class ParseUuidTestCase(base.ShakenFistTestCase):
    """Tests for parse_uuid helper function."""

    @classmethod
    def setUpClass(cls):
        cls.verify_config_patcher = mock.patch(
            'shakenfist.config.verify_config', mock.MagicMock())
        cls.verify_config_patcher.start()

        if 'shakenfist.client.ctl' in sys.modules:
            del sys.modules['shakenfist.client.ctl']

    @classmethod
    def tearDownClass(cls):
        cls.verify_config_patcher.stop()

    def setUp(self):
        super().setUp()
        from shakenfist.client.ctl import parse_uuid
        self.parse_uuid = parse_uuid

    def test_valid_uuid(self):
        valid = 'a1b2c3d4-e5f6-7890-abcd-ef1234567890'
        result = self.parse_uuid(valid)
        self.assertIsNotNone(result)
        self.assertEqual(str(result), valid)

    def test_valid_uuid_uppercase(self):
        valid = 'A1B2C3D4-E5F6-7890-ABCD-EF1234567890'
        result = self.parse_uuid(valid)
        self.assertIsNotNone(result)

    def test_invalid_uuid(self):
        invalid = 'not-a-uuid'
        result = self.parse_uuid(invalid)
        self.assertIsNone(result)

    def test_empty_string(self):
        result = self.parse_uuid('')
        self.assertIsNone(result)

    def test_partial_uuid(self):
        partial = 'a1b2c3d4-e5f6'
        result = self.parse_uuid(partial)
        self.assertIsNone(result)


class MigrationPrecheckTestCase(base.ShakenFistTestCase):
    """Tests for migration_precheck function."""

    @classmethod
    def setUpClass(cls):
        cls.verify_config_patcher = mock.patch(
            'shakenfist.config.verify_config', mock.MagicMock())
        cls.verify_config_patcher.start()

        if 'shakenfist.client.ctl' in sys.modules:
            del sys.modules['shakenfist.client.ctl']

    @classmethod
    def tearDownClass(cls):
        cls.verify_config_patcher.stop()

    def setUp(self):
        super().setUp()
        from shakenfist.client.ctl import migration_precheck
        self.migration_precheck = migration_precheck

    @mock.patch('shakenfist.client.ctl.mariadb')
    @mock.patch('click.echo')
    def test_precheck_dry_run(self, mock_echo, mock_mariadb):
        result = self.migration_precheck(dry_run=True)
        self.assertTrue(result)
        mock_mariadb.ensure_schema.assert_not_called()

    @mock.patch('shakenfist.client.ctl.mariadb')
    @mock.patch('click.echo')
    def test_precheck_not_dry_run(self, mock_echo, mock_mariadb):
        result = self.migration_precheck(dry_run=False)
        self.assertTrue(result)
        mock_mariadb.ensure_schema.assert_called_once()
        mock_echo.assert_called_once()


class MigrationPostcheckTestCase(base.ShakenFistTestCase):
    """Tests for migration_postcheck function."""

    @classmethod
    def setUpClass(cls):
        cls.verify_config_patcher = mock.patch(
            'shakenfist.config.verify_config', mock.MagicMock())
        cls.verify_config_patcher.start()

        if 'shakenfist.client.ctl' in sys.modules:
            del sys.modules['shakenfist.client.ctl']

    @classmethod
    def tearDownClass(cls):
        cls.verify_config_patcher.stop()

    def setUp(self):
        super().setUp()
        from shakenfist.client.ctl import migration_postcheck
        self.migration_postcheck = migration_postcheck

    @mock.patch('click.echo')
    def test_postcheck_dry_run(self, mock_echo):
        self.migration_postcheck(dry_run=True)
        mock_echo.assert_called_once()
        self.assertIn('dry run', mock_echo.call_args[0][0].lower())

    @mock.patch('click.echo')
    def test_postcheck_not_dry_run(self, mock_echo):
        self.migration_postcheck(dry_run=False)
        mock_echo.assert_called_once()
        self.assertIn('complete', mock_echo.call_args[0][0].lower())


class CliCommandsTestCase(base.ShakenFistTestCase):
    """Tests for Click CLI commands."""

    @classmethod
    def setUpClass(cls):
        cls.verify_config_patcher = mock.patch(
            'shakenfist.config.verify_config', mock.MagicMock())
        cls.verify_config_patcher.start()

        if 'shakenfist.client.ctl' in sys.modules:
            del sys.modules['shakenfist.client.ctl']

    @classmethod
    def tearDownClass(cls):
        cls.verify_config_patcher.stop()

    def setUp(self):
        super().setUp()
        self.runner = CliRunner()

    @mock.patch('shakenfist.client.ctl.Namespace')
    def test_bootstrap_system_key(self, mock_namespace):
        from shakenfist.client.ctl import bootstrap_system_key

        mock_ns = mock.MagicMock()
        mock_namespace.new.return_value = mock_ns

        result = self.runner.invoke(bootstrap_system_key, ['mykey', 'myvalue'])

        self.assertEqual(result.exit_code, 0)
        mock_namespace.new.assert_called_once_with('system')
        # No --scope means scopes=None, the historical unscoped wildcard, so
        # the deploy key task is unchanged by the --scope option.
        mock_ns.add_key.assert_called_once_with('mykey', 'myvalue', scopes=None)
        self.assertIn('Done', result.output)

    @mock.patch('shakenfist.client.ctl.Namespace')
    def test_bootstrap_system_key_with_scopes(self, mock_namespace):
        from shakenfist.client.ctl import bootstrap_system_key

        mock_ns = mock.MagicMock()
        mock_namespace.new.return_value = mock_ns

        result = self.runner.invoke(
            bootstrap_system_key,
            ['kerbside', 'myvalue',
             '--scope', 'cluster-admin', '--scope', 'admin.read',
             '--scope', 'node.read', '--scope', 'instance.read'])

        self.assertEqual(result.exit_code, 0)
        # Repeated --scope collects into the ordered list passed to add_key,
        # so the kerbside key is minted read-only rather than wildcard.
        mock_ns.add_key.assert_called_once_with(
            'kerbside', 'myvalue',
            scopes=['cluster-admin', 'admin.read', 'node.read',
                    'instance.read'])

    @mock.patch('shakenfist.client.ctl.Namespace')
    def test_bootstrap_system_key_refuses_a_malformed_scope(self, mock_namespace):
        from shakenfist.client.ctl import bootstrap_system_key

        mock_ns = mock.MagicMock()
        mock_namespace.new.return_value = mock_ns

        # add_key records whatever it is handed and nothing validates a scope
        # again, so a scope the API cannot derive mints a key which answers 403
        # on its first real request. Each of these fails closed instead, and
        # mints nothing.
        # A bare '*' is in the list on purpose: scopes.satisfies() honours it
        # as the universal wildcard, so recording it grants exactly what a key
        # with no scopes recorded grants -- a cluster administrator. --scope
        # exists to narrow a key, so it fails closed on the one value that
        # widens it, and the message points at omitting --scope instead.
        for bad in ('', '   ', 'node', 'node.', '.read', 'node.reed',
                    'cluster_admin', 'node.read.extra', '*'):
            result = self.runner.invoke(
                bootstrap_system_key, ['kerbside', 'myvalue', '--scope', bad])
            self.assertEqual(
                2, result.exit_code,
                '--scope %r was accepted; output was %s' % (bad, result.output))
            mock_ns.add_key.assert_not_called()

    @mock.patch('shakenfist.client.ctl.Namespace')
    def test_bootstrap_system_key_accepts_the_whole_vocabulary(self, mock_namespace):
        from shakenfist.client.ctl import bootstrap_system_key

        mock_namespace.new.return_value = mock.MagicMock()

        # cluster-admin is the admin axis and carries no dot by design; the
        # three verbs are what the API derives from an HTTP method, and the
        # family wildcard grants every verb in a family.
        for good in ('cluster-admin', 'node.read', 'instance.write',
                     'blob.delete', 'node.*'):
            result = self.runner.invoke(
                bootstrap_system_key, ['kerbside', 'myvalue', '--scope', good])
            self.assertEqual(
                0, result.exit_code,
                '--scope %r was refused; output was %s' % (good, result.output))

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_show_config_empty(self, mock_mariadb):
        from shakenfist.client.ctl import show_config

        mock_mariadb.get_cluster_config.return_value = {}

        result = self.runner.invoke(show_config)

        self.assertEqual(result.exit_code, 0)
        self.assertIn('{}', result.output)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_show_config_with_data(self, mock_mariadb):
        from shakenfist.client.ctl import show_config

        mock_mariadb.get_cluster_config.return_value = {'key': 'value'}

        result = self.runner.invoke(show_config)

        self.assertEqual(result.exit_code, 0)
        self.assertIn('key', result.output)
        self.assertIn('value', result.output)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_show_config_redacts_secrets(self, mock_mariadb):
        from shakenfist.client.ctl import show_config

        mock_mariadb.get_cluster_config.return_value = {
            'AUTH_SECRET_SEED': 'sekrit',
            'MARIADB_PASSWORD': 'hunter2',
            'LOKI_AUTH_HEADER': 'Basic abc123',
            'DNS_SERVER': '8.8.8.8'
        }

        result = self.runner.invoke(show_config)

        self.assertEqual(result.exit_code, 0)
        self.assertNotIn('sekrit', result.output)
        self.assertNotIn('hunter2', result.output)
        self.assertNotIn('abc123', result.output)
        self.assertIn('<redacted>', result.output)
        self.assertIn('8.8.8.8', result.output)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_show_config_numeric_token_not_redacted(self, mock_mariadb):
        from shakenfist.client.ctl import show_config

        mock_mariadb.get_cluster_config.return_value = {
            'KERBSIDE_TOKEN_DURATION': 3600,
            'AUTH_SECRET_SEED': 'sekrit'
        }

        result = self.runner.invoke(show_config)

        self.assertEqual(result.exit_code, 0)
        data = json.loads(result.output)
        self.assertEqual(3600, data['KERBSIDE_TOKEN_DURATION'])
        self.assertEqual('<redacted>', data['AUTH_SECRET_SEED'])

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_show_config_string_under_numeric_field_is_shown(
            self, mock_mariadb):
        from shakenfist.client.ctl import show_config

        # The field is declared int, so it cannot hold a credential; a
        # string stored under it is a misconfiguration verify-config will
        # refuse, and the operator reads this output to find it.
        mock_mariadb.get_cluster_config.return_value = {
            'KERBSIDE_TOKEN_DURATION': 'notanumber'
        }

        result = self.runner.invoke(show_config)

        self.assertEqual(result.exit_code, 0)
        self.assertIn('notanumber', result.output)
        self.assertNotIn('<redacted>', result.output)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_show_config_numeric_secret_redacted(self, mock_mariadb):
        from shakenfist.client.ctl import show_config

        # set-config stores an all-digit value as an int, and the deploy
        # logs this command's output, so a credential which happens to
        # be all digits must still be masked: by the field's declared
        # type for AUTH_SECRET_SEED, and by name alone for a row SFConfig
        # does not declare.
        mock_mariadb.get_cluster_config.return_value = {
            'AUTH_SECRET_SEED': 12345678,
            'SOME_PLUGIN_TOKEN': 4242,
            'API_TOKEN_DURATION': 3600,
        }

        result = self.runner.invoke(show_config)

        self.assertEqual(result.exit_code, 0)
        data = json.loads(result.output)
        self.assertEqual('<redacted>', data['AUTH_SECRET_SEED'])
        self.assertEqual('<redacted>', data['SOME_PLUGIN_TOKEN'])
        self.assertEqual(3600, data['API_TOKEN_DURATION'])
        self.assertNotIn('12345678', result.output)
        self.assertNotIn('4242', result.output)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_show_config_show_secrets(self, mock_mariadb):
        from shakenfist.client.ctl import show_config

        mock_mariadb.get_cluster_config.return_value = {
            'AUTH_SECRET_SEED': 'sekrit'
        }

        result = self.runner.invoke(show_config, ['--show-secrets'])

        self.assertEqual(result.exit_code, 0)
        self.assertIn('sekrit', result.output)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_set_config_string(self, mock_mariadb):
        from shakenfist.client.ctl import set_config

        result = self.runner.invoke(set_config, ['myflag', 'myvalue'])

        self.assertEqual(result.exit_code, 0)
        mock_mariadb.set_cluster_config.assert_called_once_with(
            'MYFLAG', 'myvalue')
        self.assertIn('Setting MYFLAG', result.output)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_set_config_bool_true(self, mock_mariadb):
        from shakenfist.client.ctl import set_config

        result = self.runner.invoke(set_config, ['myflag', 'true'])

        self.assertEqual(result.exit_code, 0)
        mock_mariadb.set_cluster_config.assert_called_once_with(
            'MYFLAG', True)
        # Verify bool conversion happened
        self.assertIn("<class 'bool'>", result.output)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_set_config_int(self, mock_mariadb):
        from shakenfist.client.ctl import set_config

        result = self.runner.invoke(set_config, ['myflag', '42'])

        self.assertEqual(result.exit_code, 0)
        mock_mariadb.set_cluster_config.assert_called_once_with(
            'MYFLAG', 42)
        self.assertIn("<class 'int'>", result.output)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_set_config_float(self, mock_mariadb):
        from shakenfist.client.ctl import set_config

        result = self.runner.invoke(set_config, ['myflag', '3.14'])

        self.assertEqual(result.exit_code, 0)
        mock_mariadb.set_cluster_config.assert_called_once_with(
            'MYFLAG', 3.14)
        self.assertIn("<class 'float'>", result.output)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_set_config_refuses_a_value_below_a_bound(self, mock_mariadb):
        from shakenfist.client.ctl import set_config

        # The row is read back by shakenfist.config at every process
        # start, so storing a value SFConfig refuses stops every daemon
        # -- and this command, the only way to undo it -- at import
        # time (#5183). It has to be refused before the write.
        result = self.runner.invoke(
            set_config, ['AGENT_OPERATION_MAX_ATTEMPTS', '0'])

        self.assertNotEqual(result.exit_code, 0)
        mock_mariadb.set_cluster_config.assert_not_called()
        self.assertIn('AGENT_OPERATION_MAX_ATTEMPTS', result.output)
        self.assertIn('greater than or equal to 1', result.output)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_set_config_refuses_a_value_above_a_bound(self, mock_mariadb):
        from shakenfist.client.ctl import set_config

        result = self.runner.invoke(
            set_config, ['DELETED_OBJECT_BATCH_SIZE', '1001'])

        self.assertNotEqual(result.exit_code, 0)
        mock_mariadb.set_cluster_config.assert_not_called()
        self.assertIn('less than or equal to 1000', result.output)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_set_config_refuses_a_value_outside_a_literal(self, mock_mariadb):
        from shakenfist.client.ctl import set_config

        # The constraint kinds fail differently inside pydantic, so a
        # Literal is checked as well as the numeric bounds: an operator
        # reaching for 'warn' in an incident and typing 'warned' gets
        # told what the choices are rather than a cluster which will
        # not start.
        result = self.runner.invoke(
            set_config, ['API_VALIDATION_MODE', 'warned'])

        self.assertNotEqual(result.exit_code, 0)
        mock_mariadb.set_cluster_config.assert_not_called()
        self.assertIn("'off', 'warn' or 'enforce'", result.output)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_set_config_refuses_a_value_of_the_wrong_type(self, mock_mariadb):
        from shakenfist.client.ctl import set_config

        # 'true' is coerced to a bool before the check, and a bool is
        # not an int as far as the environment path is concerned, so
        # this is the same brick by another route.
        result = self.runner.invoke(
            set_config, ['AGENT_OPERATION_MAX_ATTEMPTS', 'true'])

        self.assertNotEqual(result.exit_code, 0)
        mock_mariadb.set_cluster_config.assert_not_called()
        self.assertIn('valid integer', result.output)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_set_config_refusal_does_not_echo_the_value(self, mock_mariadb):
        from shakenfist.client.ctl import set_config

        # --value-from-stdin exists to keep a credential out of the
        # process table, so the refusal must not put it in the
        # terminal (or the deploy log) instead. Only pydantic's message
        # is rendered, never its input.
        result = self.runner.invoke(
            set_config,
            ['AGENT_OPERATION_MAX_ATTEMPTS', '--value-from-stdin'],
            input='sekrit\n')

        self.assertNotEqual(result.exit_code, 0)
        mock_mariadb.set_cluster_config.assert_not_called()
        self.assertNotIn('sekrit', result.output)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_set_config_accepts_a_boundary_value(self, mock_mariadb):
        from shakenfist.client.ctl import set_config

        # ge=0 means zero is a legitimate setting -- here, rotation
        # cooldown disabled -- and the check must not over-refuse the
        # edge of the range it enforces.
        result = self.runner.invoke(
            set_config,
            ['FEDERATION_JWKS_ROTATION_COOLDOWN_SECONDS', '0'])

        self.assertEqual(result.exit_code, 0)
        mock_mariadb.set_cluster_config.assert_called_once_with(
            'FEDERATION_JWKS_ROTATION_COOLDOWN_SECONDS', 0)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_set_config_still_stores_an_undeclared_flag(self, mock_mariadb):
        from shakenfist.client.ctl import set_config

        # Deliberate: cluster_config is also a general key/value store,
        # and set-config is how a row is seeded before the code which
        # reads it ships. An undeclared name has no constraint to check,
        # so it is stored whatever it holds.
        result = self.runner.invoke(
            set_config, ['NOT_A_DECLARED_FIELD', '0'])

        self.assertEqual(result.exit_code, 0)
        mock_mariadb.set_cluster_config.assert_called_once_with(
            'NOT_A_DECLARED_FIELD', 0)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_set_config_refuses_by_the_canonical_name(self, mock_mariadb):
        from shakenfist.client.ctl import set_config

        # A lower-case row is the same row to pydantic-settings, so it
        # bricks the cluster just as effectively and has to be refused
        # the same way.
        result = self.runner.invoke(
            set_config, ['agent_operation_max_attempts', '0'])

        self.assertNotEqual(result.exit_code, 0)
        mock_mariadb.set_cluster_config.assert_not_called()

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_set_config_stores_the_canonical_name(self, mock_mariadb):
        from shakenfist.client.ctl import set_config

        result = self.runner.invoke(
            set_config, ['kerbside_url', 'https://kerbside.example.com'])

        # pydantic-settings would have matched the lower-case row to
        # KERBSIDE_URL anyway; storing it that way means every name check
        # (the export filter, redaction, the deploy preflight) sees the
        # row the loader sees.
        self.assertEqual(result.exit_code, 0)
        mock_mariadb.set_cluster_config.assert_called_once_with(
            'KERBSIDE_URL', 'https://kerbside.example.com')
        self.assertIn('Setting KERBSIDE_URL', result.output)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_set_config_redacts_by_the_canonical_name(self, mock_mariadb):
        from shakenfist.client.ctl import set_config

        result = self.runner.invoke(
            set_config, ['auth_secret_seed', 'sekrit'])

        self.assertEqual(result.exit_code, 0)
        mock_mariadb.set_cluster_config.assert_called_once_with(
            'AUTH_SECRET_SEED', 'sekrit')
        self.assertNotIn('sekrit', result.output)
        self.assertIn('<redacted>', result.output)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_unset_config_uses_the_canonical_name(self, mock_mariadb):
        from shakenfist.client.ctl import unset_config

        result = self.runner.invoke(unset_config, ['kerbside_url'])

        self.assertEqual(result.exit_code, 0)
        mock_mariadb.delete_cluster_config.assert_called_once_with(
            'KERBSIDE_URL')
        self.assertIn('Unsetting KERBSIDE_URL', result.output)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_set_config_value_from_stdin(self, mock_mariadb):
        from shakenfist.client.ctl import set_config

        result = self.runner.invoke(
            set_config, ['myflag', '--value-from-stdin'], input='myvalue\n')

        self.assertEqual(result.exit_code, 0)
        mock_mariadb.set_cluster_config.assert_called_once_with(
            'MYFLAG', 'myvalue')
        self.assertNotIn('myvalue', result.output)
        self.assertIn('<redacted>', result.output)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_set_config_secret_flag_not_echoed(self, mock_mariadb):
        from shakenfist.client.ctl import set_config

        result = self.runner.invoke(
            set_config, ['AUTH_SECRET_SEED', 'sekrit'])

        self.assertEqual(result.exit_code, 0)
        mock_mariadb.set_cluster_config.assert_called_once_with(
            'AUTH_SECRET_SEED', 'sekrit')
        self.assertNotIn('sekrit', result.output)
        self.assertIn('<redacted>', result.output)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_set_config_value_arg_and_stdin_conflict(self, mock_mariadb):
        from shakenfist.client.ctl import set_config

        result = self.runner.invoke(
            set_config, ['myflag', 'myvalue', '--value-from-stdin'])

        self.assertNotEqual(result.exit_code, 0)
        mock_mariadb.set_cluster_config.assert_not_called()

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_set_config_no_value(self, mock_mariadb):
        from shakenfist.client.ctl import set_config

        result = self.runner.invoke(set_config, ['myflag'])

        self.assertNotEqual(result.exit_code, 0)
        mock_mariadb.set_cluster_config.assert_not_called()

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_unset_config(self, mock_mariadb):
        from shakenfist.client.ctl import unset_config

        result = self.runner.invoke(unset_config, ['myflag'])

        self.assertEqual(result.exit_code, 0)
        mock_mariadb.delete_cluster_config.assert_called_once_with('MYFLAG')
        self.assertIn('Unsetting MYFLAG', result.output)

    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_unset_config_no_flag(self, mock_mariadb):
        from shakenfist.client.ctl import unset_config

        result = self.runner.invoke(unset_config, [])

        self.assertNotEqual(result.exit_code, 0)
        mock_mariadb.delete_cluster_config.assert_not_called()

    @mock.patch('shakenfist.client.ctl.Namespace')
    def test_bootstrap_system_key_from_stdin(self, mock_namespace):
        from shakenfist.client.ctl import bootstrap_system_key

        mock_ns = mock.MagicMock()
        mock_namespace.new.return_value = mock_ns

        result = self.runner.invoke(
            bootstrap_system_key, ['mykey', '--key-from-stdin'],
            input='myvalue\n')

        self.assertEqual(result.exit_code, 0)
        mock_namespace.new.assert_called_once_with('system')
        mock_ns.add_key.assert_called_once_with('mykey', 'myvalue', scopes=None)

    @mock.patch('shakenfist.client.ctl.sf_config')
    def test_verify_config(self, mock_sf_config):
        from shakenfist.client.ctl import verify_config

        result = self.runner.invoke(verify_config)

        self.assertEqual(result.exit_code, 0)
        mock_sf_config.verify_config.assert_called_once()
        self.assertIn('ok', result.output.lower())

    @mock.patch('shakenfist.client.ctl.config')
    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_ensure_mariadb_schema_no_host(self, mock_mariadb, mock_config):
        from shakenfist.client.ctl import ensure_mariadb_schema

        mock_config.MARIADB_HOST = ''

        result = self.runner.invoke(ensure_mariadb_schema)

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn('MARIADB_HOST', result.output)

    @mock.patch('shakenfist.client.ctl.config')
    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_ensure_mariadb_schema_success(self, mock_mariadb, mock_config):
        from shakenfist.client.ctl import ensure_mariadb_schema

        mock_config.MARIADB_HOST = 'localhost'
        mock_mariadb.ensure_schema.return_value = [
            {'table': 'test', 'migrated': True, 'start_version': 0,
             'end_version': 1}
        ]

        result = self.runner.invoke(ensure_mariadb_schema)

        self.assertEqual(result.exit_code, 0)
        mock_mariadb.ensure_schema.assert_called_once()
        self.assertIn('verified', result.output.lower())

    @mock.patch('shakenfist.client.ctl.config')
    @mock.patch('shakenfist.client.ctl.mariadb')
    def test_ensure_mariadb_schema_short_of_target_fails(
            self, mock_mariadb, mock_config):
        """A table left below its target is a failure, not "up to date".

        sf-database refuses to start on any table below the version the
        release expects, so a schema run which could not apply a step --
        the network_interfaces v4 constraint losing a lock wait, say --
        must not report itself verified and exit zero, or the deploy
        only finds out at the gateway restart.
        """
        from shakenfist.client.ctl import ensure_mariadb_schema

        mock_config.MARIADB_HOST = 'localhost'
        mock_mariadb.ensure_schema.return_value = [
            {'table': 'fine', 'migrated': False, 'start_version': 2,
             'end_version': 2, 'target_version': 2},
            {'table': 'network_interfaces', 'migrated': False,
             'start_version': 3, 'end_version': 3, 'target_version': 4},
            {'altered_columns': [], 'migrated': False},
        ]

        result = self.runner.invoke(ensure_mariadb_schema)

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn("'network_interfaces' is at version 3, short of "
                      'version 4', result.output)
        self.assertNotIn('up to date (version 3)', result.output)
        self.assertNotIn('verified', result.output.lower())

    @mock.patch('shakenfist.client.ctl.vdi_tokens')
    def test_ensure_kerbside_signing_key_creates(self, mock_vdi_tokens):
        from shakenfist.client.ctl import ensure_kerbside_signing_key

        mock_vdi_tokens.ensure_signing_key.return_value = ({
            'active_kid': 'abcd1234',
            'keys': [{'kid': 'abcd1234', 'private_pem': 'PRIVATE-1',
                      'public_pem': 'PUBLIC-1', 'created': 1}],
        }, True)

        result = self.runner.invoke(ensure_kerbside_signing_key)

        self.assertEqual(result.exit_code, 0)
        mock_vdi_tokens.ensure_signing_key.assert_called_once()
        # The first line distinguishes creation from a no-op, so the
        # deployer's changed_when can be truthful (issue 4704).
        self.assertIn('Created a new signing key.', result.output)
        self.assertNotIn('Found an existing signing key.', result.output)
        self.assertIn('abcd1234', result.output)
        self.assertIn('1', result.output)
        self.assertNotIn('PRIVATE', result.output)

    @mock.patch('shakenfist.client.ctl.vdi_tokens')
    def test_ensure_kerbside_signing_key_idempotent(self, mock_vdi_tokens):
        from shakenfist.client.ctl import ensure_kerbside_signing_key

        mock_vdi_tokens.ensure_signing_key.return_value = ({
            'active_kid': 'abcd1234',
            'keys': [{'kid': 'abcd1234', 'private_pem': 'PRIVATE-1',
                      'public_pem': 'PUBLIC-1', 'created': 1}],
        }, False)

        first = self.runner.invoke(ensure_kerbside_signing_key)
        second = self.runner.invoke(ensure_kerbside_signing_key)

        self.assertEqual(first.exit_code, 0)
        self.assertEqual(second.exit_code, 0)
        self.assertIn('Found an existing signing key.', first.output)
        self.assertNotIn('Created a new signing key.', first.output)
        self.assertIn('abcd1234', first.output)
        self.assertIn('abcd1234', second.output)
        self.assertEqual(mock_vdi_tokens.ensure_signing_key.call_count, 2)
        # The command itself never writes; ensure_signing_key() is the
        # idempotent primitive and it is up to it (tested separately in
        # test_vdi_tokens.py) to avoid a second write.
        mock_vdi_tokens.rotate_signing_key.assert_not_called()
        self.assertNotIn('PRIVATE', first.output)
        self.assertNotIn('PRIVATE', second.output)

    @mock.patch('shakenfist.client.ctl.vdi_tokens')
    def test_rotate_kerbside_signing_key_changes_active_kid(
            self, mock_vdi_tokens):
        from shakenfist.client.ctl import rotate_kerbside_signing_key

        mock_vdi_tokens.rotate_signing_key.return_value = {
            'active_kid': 'newkid99',
            'keys': [
                {'kid': 'newkid99', 'private_pem': 'PRIVATE-NEW',
                 'public_pem': 'PUBLIC-NEW', 'created': 2},
                {'kid': 'abcd1234', 'private_pem': 'PRIVATE-1',
                 'public_pem': 'PUBLIC-1', 'created': 1},
            ],
        }

        result = self.runner.invoke(rotate_kerbside_signing_key)

        self.assertEqual(result.exit_code, 0)
        mock_vdi_tokens.rotate_signing_key.assert_called_once()
        self.assertIn('newkid99', result.output)
        self.assertIn('2', result.output)
        self.assertNotIn('PRIVATE', result.output)


class NodeCommandsTestCase(base.ShakenFistTestCase):
    """Tests for node-related CLI commands."""

    @classmethod
    def setUpClass(cls):
        cls.verify_config_patcher = mock.patch(
            'shakenfist.config.verify_config', mock.MagicMock())
        cls.verify_config_patcher.start()

        if 'shakenfist.client.ctl' in sys.modules:
            del sys.modules['shakenfist.client.ctl']

    @classmethod
    def tearDownClass(cls):
        cls.verify_config_patcher.stop()

    def setUp(self):
        super().setUp()
        self.runner = CliRunner()

    @mock.patch('shakenfist.client.ctl.config')
    @mock.patch('shakenfist.client.ctl.Node')
    def test_initialise_node_with_args(self, mock_node_cls, mock_config):
        from shakenfist.client.ctl import initialise_node

        mock_node = mock.MagicMock()
        mock_node.state.value = 'created'
        mock_node_cls.new.return_value = mock_node

        result = self.runner.invoke(
            initialise_node,
            ['--node-name', 'test-node', '--node-mesh-ip', '192.168.1.1'])

        self.assertEqual(result.exit_code, 0)
        mock_node_cls.new.assert_called_once_with('test-node', '192.168.1.1')

    @mock.patch('shakenfist.client.ctl.config')
    @mock.patch('shakenfist.client.ctl.Node')
    def test_initialise_node_uses_config_defaults(self, mock_node_cls, mock_config):
        from shakenfist.client.ctl import initialise_node

        mock_config.NODE_NAME = 'config-node'
        mock_config.NODE_MESH_IP = '10.0.0.1'
        mock_node = mock.MagicMock()
        mock_node.state.value = 'created'
        mock_node_cls.new.return_value = mock_node

        result = self.runner.invoke(initialise_node)

        self.assertEqual(result.exit_code, 0)
        mock_node_cls.new.assert_called_once_with('config-node', '10.0.0.1')

    @mock.patch('shakenfist.client.ctl.config')
    @mock.patch('shakenfist.client.ctl.Node')
    def test_register_daemon(self, mock_node_cls, mock_config):
        from shakenfist.client.ctl import register_daemon

        mock_config.NODE_NAME = 'test-node'
        mock_node = mock.MagicMock()
        mock_node.state.value = 'created'
        mock_node.get_daemon_state.return_value = mock.MagicMock(value='running')
        mock_node_cls.from_db.return_value = mock_node

        result = self.runner.invoke(register_daemon, ['api', 'cluster'])

        self.assertEqual(result.exit_code, 0)
        self.assertEqual(mock_node.register_daemon.call_count, 2)

    @mock.patch('shakenfist.client.ctl.config')
    @mock.patch('shakenfist.client.ctl.Node')
    def test_register_daemon_node_not_found(self, mock_node_cls, mock_config):
        from shakenfist.client.ctl import register_daemon

        mock_config.NODE_NAME = 'test-node'
        mock_node_cls.from_db.return_value = None

        result = self.runner.invoke(register_daemon, ['api'])

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn('not found', result.output)

    @mock.patch('shakenfist.client.ctl.config')
    @mock.patch('shakenfist.client.ctl.Node')
    def test_deregister_daemon(self, mock_node_cls, mock_config):
        from shakenfist.client.ctl import deregister_daemon

        mock_config.NODE_NAME = 'test-node'
        mock_node = mock.MagicMock()
        mock_node.state.value = 'created'
        mock_node_cls.from_db.return_value = mock_node

        result = self.runner.invoke(deregister_daemon, ['api'])

        self.assertEqual(result.exit_code, 0)
        mock_node.deregister_daemon.assert_called_once_with('api')

    @mock.patch('shakenfist.client.ctl.config')
    @mock.patch('shakenfist.client.ctl.Node')
    def test_stop_daemon(self, mock_node_cls, mock_config):
        from shakenfist.client.ctl import stop

        mock_config.NODE_NAME = 'test-node'
        mock_node = mock.MagicMock()
        mock_node.state.value = 'created'
        mock_node_cls.from_db.return_value = mock_node

        result = self.runner.invoke(stop, ['api'])

        self.assertEqual(result.exit_code, 0)
        mock_node.set_daemon_state.assert_called_once()

    @mock.patch('shakenfist.client.ctl.config')
    @mock.patch('shakenfist.client.ctl.Node.from_db')
    def test_return_node_to_service_accepts_every_returnable_state(
            self, mock_from_db, mock_config):
        # error, deleted and missing are the states state_targets says a node
        # returns to created from, and before issue 5302 only error had an
        # implementation -- a deleted node could only be recovered by a
        # hand-written database write.
        from shakenfist.client.ctl import RETURN_TO_SERVICE_STATES
        from shakenfist.client.ctl import return_node_to_service

        for state in RETURN_TO_SERVICE_STATES:
            node = _FakeStateNode(state)
            mock_from_db.reset_mock()
            mock_from_db.return_value = node

            result = self.runner.invoke(
                return_node_to_service, ['--node-name', 'sf-6'])

            self.assertEqual(result.exit_code, 0, state)
            mock_from_db.assert_called_once_with('sf-6')
            self.assertEqual('created', node._state)
            self.assertEqual(1, len(node.events), state)
            self.assertIn('created', result.output)

    @mock.patch('shakenfist.client.ctl.config')
    @mock.patch('shakenfist.client.ctl.Node.from_db')
    def test_return_node_to_service_uses_config_default(
            self, mock_from_db, mock_config):
        from shakenfist.client.ctl import return_node_to_service

        mock_config.NODE_NAME = 'config-node'
        mock_from_db.return_value = _FakeStateNode('error')

        result = self.runner.invoke(return_node_to_service)

        self.assertEqual(result.exit_code, 0)
        mock_from_db.assert_called_once_with('config-node')

    @mock.patch('shakenfist.client.ctl.config')
    @mock.patch('shakenfist.client.ctl.Node.from_db')
    def test_return_node_to_service_refuses_a_node_in_service(
            self, mock_from_db, mock_config):
        from shakenfist.client.ctl import return_node_to_service

        node = _FakeStateNode('created')
        mock_from_db.return_value = node

        result = self.runner.invoke(
            return_node_to_service, ['--node-name', 'sf-1'])

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn('nothing to return', result.output)
        self.assertEqual('created', node._state)
        self.assertEqual([], node.events)

    @mock.patch('shakenfist.client.ctl.config')
    @mock.patch('shakenfist.client.ctl.Node.from_db')
    def test_return_node_to_service_node_not_found(
            self, mock_from_db, mock_config):
        from shakenfist.client.ctl import return_node_to_service

        mock_from_db.return_value = None

        result = self.runner.invoke(
            return_node_to_service, ['--node-name', 'nope'])

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn('not found', result.output)

    def test_clear_node_error_is_an_alias(self):
        # The operator guide, the node resource health CI suite and muscle
        # memory all know the old name.
        from shakenfist.client.ctl import cli
        from shakenfist.client.ctl import return_node_to_service

        self.assertIs(return_node_to_service,
                      cli.commands['clear-node-error'])
        self.assertIs(return_node_to_service,
                      cli.commands['return-node-to-service'])


class GatewayHealthCommandTestCase(base.ShakenFistTestCase):
    """Tests for the gateway-health CLI command (the DB-tier roll gate)."""

    @classmethod
    def setUpClass(cls):
        cls.verify_config_patcher = mock.patch(
            'shakenfist.config.verify_config', mock.MagicMock())
        cls.verify_config_patcher.start()

        if 'shakenfist.client.ctl' in sys.modules:
            del sys.modules['shakenfist.client.ctl']

    @classmethod
    def tearDownClass(cls):
        cls.verify_config_patcher.stop()

    def setUp(self):
        super().setUp()
        self.runner = CliRunner()

    @mock.patch('grpc_health.v1.health_pb2_grpc.HealthStub')
    @mock.patch('shakenfist.client.ctl.make_database_channel')
    def test_serving_exits_zero(self, mock_channel, mock_stub):
        from grpc_health.v1 import health_pb2
        from shakenfist.client.ctl import gateway_health

        mock_stub.return_value.Check.return_value = \
            health_pb2.HealthCheckResponse(
                status=health_pb2.HealthCheckResponse.SERVING)

        result = self.runner.invoke(gateway_health, ['--host', '10.0.0.9'])

        self.assertEqual(0, result.exit_code)
        self.assertIn('SERVING', result.output)
        # The channel is always closed, success or failure.
        mock_channel.return_value.close.assert_called_once()

    @mock.patch('grpc_health.v1.health_pb2_grpc.HealthStub')
    @mock.patch('shakenfist.client.ctl.make_database_channel')
    def test_not_serving_exits_nonzero(self, mock_channel, mock_stub):
        from grpc_health.v1 import health_pb2
        from shakenfist.client.ctl import gateway_health

        mock_stub.return_value.Check.return_value = \
            health_pb2.HealthCheckResponse(
                status=health_pb2.HealthCheckResponse.NOT_SERVING)

        result = self.runner.invoke(gateway_health, ['--host', '10.0.0.9'])

        self.assertNotEqual(0, result.exit_code)
        mock_channel.return_value.close.assert_called_once()

    @mock.patch('grpc_health.v1.health_pb2_grpc.HealthStub')
    @mock.patch('shakenfist.client.ctl.make_database_channel')
    def test_default_host_is_node_mesh_ip(self, mock_channel, mock_stub):
        from grpc_health.v1 import health_pb2
        from shakenfist.client import ctl

        mock_stub.return_value.Check.return_value = \
            health_pb2.HealthCheckResponse(
                status=health_pb2.HealthCheckResponse.SERVING)

        # No --host: the probe must fall back to this node's own mesh IP,
        # which is what the deploy-time roll gate relies on.
        result = self.runner.invoke(ctl.gateway_health, [])

        self.assertEqual(0, result.exit_code)
        mock_channel.assert_called_once_with(
            [ctl.config.NODE_MESH_IP], ctl.config.MARIADB_GATEWAY_PORT)

    @mock.patch('grpc_health.v1.health_pb2_grpc.HealthStub')
    @mock.patch('shakenfist.client.ctl.make_database_channel')
    def test_rpc_error_exits_nonzero(self, mock_channel, mock_stub):
        from shakenfist.client.ctl import gateway_health

        mock_stub.return_value.Check.side_effect = Exception('boom')

        result = self.runner.invoke(gateway_health, ['--host', '10.0.0.9'])

        self.assertNotEqual(0, result.exit_code)
        mock_channel.return_value.close.assert_called_once()


class NamespaceNameHealthCommandTestCase(base.ShakenFistTestCase):
    """Tests for the namespace-name-health CLI command.

    The report for namespace names which predate the create-time guard
    and were never migrated (issue 5481).
    """

    @classmethod
    def setUpClass(cls):
        cls.verify_config_patcher = mock.patch(
            'shakenfist.config.verify_config', mock.MagicMock())
        cls.verify_config_patcher.start()

        if 'shakenfist.client.ctl' in sys.modules:
            del sys.modules['shakenfist.client.ctl']

    @classmethod
    def tearDownClass(cls):
        cls.verify_config_patcher.stop()

    def setUp(self):
        super().setUp()
        self.runner = CliRunner()

    def _namespaces(self, *names):
        return [mock.MagicMock(uuid=name) for name in names]

    @mock.patch('shakenfist.client.ctl.Namespaces')
    def test_conformant_names_exit_zero(self, mock_namespaces):
        from shakenfist.client.ctl import namespace_name_health

        mock_namespaces.return_value = self._namespaces(
            'system', 'ci_namespace', 'a-b')

        result = self.runner.invoke(namespace_name_health, [])

        self.assertEqual(0, result.exit_code)
        self.assertIn('conformant', result.output)
        # Only active namespaces: a deleted one holds no network, so
        # nothing renders its name.
        mock_namespaces.assert_called_once_with(filters=[], prefilter='active')

    @mock.patch('shakenfist.client.ctl.Namespaces')
    def test_an_unsafe_name_is_named_and_exits_nonzero(self, mock_namespaces):
        from shakenfist.client.ctl import namespace_name_health

        mock_namespaces.return_value = self._namespaces(
            'system', 'legacy\nlog-queries')

        result = self.runner.invoke(namespace_name_health, [])

        self.assertNotEqual(0, result.exit_code)
        # repr(), so the name cannot carry a terminal escape or break
        # the report into two lines of its own.
        self.assertIn("'legacy\\nlog-queries'", result.output)
        self.assertNotIn("'system'", result.output)

    @mock.patch('shakenfist.client.ctl.Namespaces')
    def test_an_unavailable_database_is_not_an_all_clear(
            self, mock_namespaces):
        from shakenfist.client import ctl

        mock_namespaces.side_effect = ctl.exceptions.DatabaseUnavailable(
            'no tier')

        result = self.runner.invoke(ctl.namespace_name_health, [])

        self.assertNotEqual(0, result.exit_code)
        self.assertIn('unavailable', result.output)
        self.assertNotIn('conformant', result.output)
