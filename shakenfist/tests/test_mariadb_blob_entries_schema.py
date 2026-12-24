# Copyright 2026 Michael Still and contributors.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.

"""What blob_entries and blob_chunks are declared to be.

The schema fingerprints record what every versioned table compiles to,
so a column type or an index which moves without its version moving
already fails. What they cannot say is which of those declarations is
load bearing, and three of these are:

* ``name`` carries a collation and ``namespace`` deliberately carries
  none. Making the two consistent is the bug, so a test which only
  compared them to each other would pass on the wrong answer.
* The entries primary key spends 2,428 of InnoDB's 3,072 byte index
  key limit. The number is checked as that number rather than as "the
  call did not raise", because the way this check fails is by not
  running: ``_check_table_limits()`` works nothing out for itself and
  silently ignores a key which is not in the indexes it is handed.
* ``blob_chunks`` carries a reverse index on ``chunk_blob_uuid`` which
  nothing in this tree reads yet. It is here for the reference count,
  which cannot afford a table scan on the reaper's path.
"""

import ast
import inspect
import textwrap
from unittest import mock

import sqlalchemy as sa
from sqlalchemy.dialects.mysql import mariadb as mariadb_dialect

from shakenfist import constants
from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.schema import sqlalchemy as sfsa
from shakenfist.tests import base


def _key_bytes(columns, names):
    """What _check_table_limits() would charge this index key.

    Built from the same ``_column_bytes()`` the check uses, over the
    real column objects, so this cannot agree with the table while
    disagreeing with the check.
    """
    by_name = {column.name: sfsa._column_bytes(column.type)
               for column in columns}
    return sum(by_name[name][0] for name in names)


class BlobEntriesTableTestCase(base.ShakenFistTestCase):
    """The hand-built blob_entries declaration."""

    def setUp(self):
        super().setUp()
        self.table = mariadb._get_blob_entries_table()

    def test_columns(self):
        dialect = mariadb_dialect.MariaDBDialect()
        self.assertEqual(
            {
                'container_blob_uuid': 'CHAR(32) NOT NULL',
                'namespace': 'VARCHAR(63) NOT NULL',
                'name': ('VARCHAR(512) COLLATE utf8mb4_nopad_bin '
                         'NOT NULL'),
                'member_blob_uuid': 'CHAR(32) NOT NULL',
                'offset': 'BIGINT NOT NULL',
                'length': 'BIGINT NOT NULL',
                'created_at': 'DOUBLE NOT NULL',
            },
            {column.name: '%s%s' % (column.type.compile(dialect=dialect),
                                    ' NULL' if column.nullable
                                    else ' NOT NULL')
             for column in self.table.columns})

    def test_primary_key(self):
        self.assertEqual(
            ['container_blob_uuid', 'namespace', 'name'],
            [column.name for column in self.table.primary_key.columns])

    def test_indexes(self):
        self.assertEqual(
            {
                'idx_blob_entries_member': ['member_blob_uuid', 'namespace',
                                            'container_blob_uuid'],
                'idx_blob_entries_range': ['container_blob_uuid', 'offset',
                                           'length'],
                'idx_blob_entries_namespace': ['namespace'],
            },
            {index.name: [column.name for column in index.columns]
             for index in self.table.indexes})

    def test_name_is_binary_and_no_pad(self):
        """The whole reason this table is not builder-made."""
        self.assertEqual('utf8mb4_nopad_bin',
                         self.table.c['name'].type.collation)

    def test_namespace_declares_no_collation(self):
        """Deliberately unlike name: it has to match namespaces.name.

        That column is under the database default, so a _bin column
        here would compare case sensitively against a key whose own
        table does not and silently match no rows.
        """
        self.assertIsNone(self.table.c['namespace'].type.collation)

    def test_namespace_width_comes_from_the_api_bound(self):
        """63, not the 255 the namespaces table itself declares."""
        self.assertEqual(constants.NAMESPACE_NAME_MAX_LENGTH,
                         self.table.c['namespace'].type.length)
        self.assertEqual(63, constants.NAMESPACE_NAME_MAX_LENGTH)

    def test_primary_key_costs_2428_bytes(self):
        self.assertEqual(
            2428,
            _key_bytes(list(self.table.columns),
                       [column.name
                        for column in self.table.primary_key.columns]))

    def test_secondary_index_keys_are_cheap(self):
        columns = list(self.table.columns)
        self.assertEqual(
            {
                'idx_blob_entries_member': 508,
                'idx_blob_entries_range': 144,
                'idx_blob_entries_namespace': 252,
            },
            {index.name: _key_bytes(
                columns, [column.name for column in index.columns])
             for index in self.table.indexes})

    def test_a_wider_name_would_be_refused(self):
        """The 2,428 figure is live arithmetic, not a recorded number.

        674 characters of name is 3,076 bytes with the rest of the key,
        four over the limit, so the same check which passes the real
        table refuses this one.
        """
        columns = [
            sa.Column('container_blob_uuid', sfsa.uuid_column_type()),
            sa.Column('namespace', sa.String(63)),
            sa.Column('name', sa.String(674, collation='utf8mb4_nopad_bin')),
        ]
        self.assertRaises(
            exceptions.InvalidSchemaDeclaration,
            sfsa._check_table_limits, 'blob_entries_probe', columns,
            [('PRIMARY', ('container_blob_uuid', 'namespace', 'name'))])


class BlobEntriesLimitCheckTestCase(base.ShakenFistTestCase):
    """_check_table_limits() is actually asked about the primary key.

    It is called from pydantic_to_sqlalchemy_table() everywhere else,
    which spells the key 'PRIMARY' in the indexes it passes. A
    hand-built caller which leaves the key out of that list gets a
    silent pass instead of a check, so what is asserted here is the
    arguments, not the absence of an exception.
    """

    def setUp(self):
        super().setUp()
        self._cached_table = mariadb._blob_entries_table
        self._original_metadata = mariadb._metadata
        mariadb._blob_entries_table = None
        mariadb._metadata = sa.MetaData()

    def tearDown(self):
        super().tearDown()
        mariadb._blob_entries_table = self._cached_table
        mariadb._metadata = self._original_metadata

    def test_the_primary_key_is_checked(self):
        with mock.patch.object(
                mariadb, '_check_table_limits',
                side_effect=sfsa._check_table_limits) as checked:
            mariadb._get_blob_entries_table()

        checked.assert_called_once()
        table_name, columns, indexes = checked.call_args.args
        self.assertEqual('blob_entries', table_name)

        by_name = dict(indexes)
        self.assertIn(
            'PRIMARY', by_name,
            'the primary key must be passed to _check_table_limits() as '
            'PRIMARY; left out, the check passes whatever the key costs')
        self.assertEqual(('container_blob_uuid', 'namespace', 'name'),
                         by_name['PRIMARY'])
        self.assertEqual(2428, _key_bytes(columns, by_name['PRIMARY']))

    def test_every_index_is_checked(self):
        with mock.patch.object(
                mariadb, '_check_table_limits',
                side_effect=sfsa._check_table_limits) as checked:
            table = mariadb._get_blob_entries_table()

        checked_names = {name for name, _ in checked.call_args.args[2]}
        self.assertEqual(
            {index.name for index in table.indexes} | {'PRIMARY'},
            checked_names)


class BlobChunksTableTestCase(base.ShakenFistTestCase):
    """The builder-made blob_chunks declaration."""

    def setUp(self):
        super().setUp()
        self.table = mariadb._get_blob_chunks_table()

    def test_columns(self):
        dialect = mariadb_dialect.MariaDBDialect()
        self.assertEqual(
            {
                'blob_uuid': 'CHAR(32) NOT NULL',
                'offset': 'BIGINT NOT NULL',
                'length': 'BIGINT NOT NULL',
                'chunk_blob_uuid': 'CHAR(32) NOT NULL',
            },
            {column.name: '%s%s' % (column.type.compile(dialect=dialect),
                                    ' NULL' if column.nullable
                                    else ' NOT NULL')
             for column in self.table.columns})

    def test_primary_key(self):
        self.assertEqual(
            ['blob_uuid', 'offset'],
            [column.name for column in self.table.primary_key.columns])

    def test_reverse_index_exists(self):
        """Nothing reads it yet; the reference count will."""
        self.assertEqual(
            {'idx_blob_chunks_chunk_blob_uuid': ['chunk_blob_uuid']},
            {index.name: [column.name for column in index.columns]
             for index in self.table.indexes})

    def test_no_surrogate_id_column(self):
        """A surrogate key would stop the compound key enforcing anything."""
        self.assertNotIn('id', self.table.c)

    def test_primary_key_costs_136_bytes(self):
        self.assertEqual(
            136,
            _key_bytes(list(self.table.columns),
                       [column.name
                        for column in self.table.primary_key.columns]))


class BlobEntriesRegistrationTestCase(base.ShakenFistTestCase):
    """The registration surface a new table needs to be migrated at all.

    A table absent from EXPECTED_SCHEMA_VERSIONS is never verified and
    never fingerprinted; one absent from ensure_schema() is created on
    a fresh install by whatever first touches it and never on an
    upgraded cluster.
    """

    def test_both_tables_are_versioned_at_1(self):
        self.assertEqual(1, mariadb.EXPECTED_SCHEMA_VERSIONS['blob_entries'])
        self.assertEqual(1, mariadb.EXPECTED_SCHEMA_VERSIONS['blob_chunks'])
        self.assertEqual(1, mariadb.BLOB_ENTRIES_VERSION)
        self.assertEqual(1, mariadb.BLOB_CHUNKS_VERSION)

    def test_ensure_schema_runs_both(self):
        called = {
            node.func.id
            for node in ast.walk(ast.parse(textwrap.dedent(
                inspect.getsource(mariadb.ensure_schema))))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
        self.assertIn('_ensure_blob_entries_schema', called)
        self.assertIn('_ensure_blob_chunks_schema', called)

    def test_register_all_tables_builds_both(self):
        called = {
            node.func.id
            for node in ast.walk(ast.parse(textwrap.dedent(
                inspect.getsource(mariadb.register_all_tables))))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
        self.assertIn('_get_blob_entries_table', called)
        self.assertIn('_get_blob_chunks_table', called)

    def test_ensure_functions_report_their_target_version(self):
        """ensure_schema() summarises these dicts, so the keys matter."""
        for name, version in (('blob_entries', mariadb.BLOB_ENTRIES_VERSION),
                              ('blob_chunks', mariadb.BLOB_CHUNKS_VERSION)):
            engine = mock.MagicMock()
            with mock.patch.object(mariadb, '_get_table_version',
                                   return_value=version), \
                    mock.patch.object(mariadb, '_set_table_version'):
                result = getattr(mariadb, '_ensure_%s_schema' % name)(engine)
            self.assertEqual(
                {'table': name, 'start_version': version,
                 'end_version': version, 'target_version': version,
                 'migrated': False},
                result)
