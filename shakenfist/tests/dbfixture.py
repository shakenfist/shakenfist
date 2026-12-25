# Copyright 2026 Michael Still and contributors
#
# Shared fixture for tests which run mariadb.py's real statements against
# a real (sqlite) database rather than a mocked engine.

import json
from unittest import mock

import sqlalchemy as sa
from sqlalchemy.dialects.mysql import INET4
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.dialects.mysql import MEDIUMTEXT
from sqlalchemy.ext.compiler import compiles

from shakenfist import mariadb


# MariaDB types sqlite cannot render, and the type it holds them in. A
# table with one of these columns fails to build at all -- CompileError,
# before a test can run a statement against it -- so a fixture which
# promises mariadb.py's own table definitions has to say what sqlite
# should do with them. None of them changes what a row means: an INET4
# address and a LONGTEXT document are the same values in text. Registered
# for the sqlite dialect only, so nothing a deployment builds is affected.
_SQLITE_TYPE_SHIMS = {
    INET4: 'VARCHAR(15)',
    LONGTEXT: 'TEXT',
    MEDIUMTEXT: 'TEXT',
}

for _mariadb_type, _sqlite_type in _SQLITE_TYPE_SHIMS.items():
    compiles(_mariadb_type, 'sqlite')(
        lambda type_, compiler, _rendered=_sqlite_type, **kw: _rendered)


def snapshot_table_state() -> dict:
    """Every mariadb global which holds a table definition.

    The table caches and the MetaData they are defined in have to be
    saved and restored together: a cache pointing into one MetaData
    while mariadb._metadata is another is the state in which
    register_all_tables() returns tables that _get_metadata() cannot
    see, and a walk of the schema comes back empty. Any test which
    reaches a table getter outside MariaDBTableFixture should take this
    snapshot and restore it, rather than listing the globals it thinks
    it touches -- register_all_tables() touches all of them.
    """
    saved = {
        name: getattr(mariadb, name)
        for name in dir(mariadb)
        # The table *caches*, not the _get_*_table functions which
        # populate them -- hence the callable() test.
        if (name.startswith('_') and name.endswith('_table')
            and not callable(getattr(mariadb, name)))}
    saved['_metadata'] = mariadb._metadata
    return saved


def reset_table_state(saved: dict) -> None:
    """Clear every global in a snapshot, so the next getter rebuilds."""
    for name in saved:
        if name != '_metadata':
            setattr(mariadb, name, None)
    mariadb._metadata = None


def restore_table_state(saved: dict) -> None:
    for name, value in saved.items():
        setattr(mariadb, name, value)


class MariaDBTableFixture:
    """Give a test its own sqlite engine built from mariadb's own metadata.

    Tests which want to prove a statement *matches a row* -- rather than
    that it has the right shape -- have to build the tables from
    mariadb.py's own ``sa.Table`` definitions, so the column types under
    test are the ones that ship. Doing that means clearing mariadb's
    cached table objects and its ``MetaData``, all of which are module
    globals, and the clearing is what makes this a fixture rather than a
    helper function: left cleared, the module afterwards holds a
    ``MetaData`` describing only the handful of tables one test built, and
    any later test in the same worker which walks the full schema sees a
    truncated one. That is a real failure this suite has had, and it only
    shows up when the tests run together, never when one is run alone.

    Mix this in ahead of the base test case and call ``build_engine()``.
    """

    def setUp(self):
        super().setUp()

        self._saved_mariadb_state = snapshot_table_state()
        self.addCleanup(self._restore_mariadb_state)

        # The caches and the metadata are cleared here rather than in
        # build_engine(), so that a test which reaches a table getter
        # without building an engine -- one driving a failure path with a
        # mocked engine, say -- still gets a private MetaData. Restoring
        # a cache cannot undo a table *definition*: a getter which ran
        # against the outer MetaData leaves the table defined in it
        # while the restore puts the cache back to None, and the next
        # register_all_tables() in that worker dies on "Table
        # 'blob_attributes' is already defined for this MetaData
        # instance". That reached a pull request as an order-dependent
        # failure in an unrelated test module (issue #4965).
        self._reset_mariadb_tables()

        self.mariadb_config = mock.patch(
            'shakenfist.mariadb.config', mock.MagicMock())
        self.mariadb_config.start()
        self.addCleanup(self.mariadb_config.stop)

    def _reset_mariadb_tables(self):
        reset_table_state(self._saved_mariadb_state)

    def _restore_mariadb_state(self):
        restore_table_state(self._saved_mariadb_state)

    def build_engine(self, table_getters, json_shims=False,
                     autoincrement_bigint_keys=False):
        """Build an in-memory sqlite engine holding the named tables.

        ``table_getters`` is a list of mariadb's ``_get_*_table``
        functions. Their caches are cleared first so the tables are
        rebuilt against a fresh ``MetaData``.

        ``autoincrement_bigint_keys`` makes sqlite assign the BIGINT
        AUTO_INCREMENT primary keys (work_queue.id,
        cluster_operation_targets.sequence_number) the way MariaDB does,
        so production INSERTs which leave them out run unmodified. sqlite
        only autoincrements a column declared INTEGER PRIMARY KEY, so such
        a key is narrowed to Integer on this test's private copy of the
        table. Every other column keeps its production type.
        """
        # Idempotent with the reset in setUp(): a test which builds two
        # engines gets a fresh MetaData for each.
        self._reset_mariadb_tables()

        engine = sa.create_engine('sqlite:///:memory:')
        register_mariadb_collation_shims(engine)
        if json_shims:
            register_mariadb_json_shims(engine)
        built = [getter() for getter in table_getters]
        if autoincrement_bigint_keys:
            for table in built:
                keys = list(table.primary_key.columns)
                if (len(keys) == 1 and isinstance(keys[0].type, sa.BigInteger)
                        and keys[0].autoincrement in (True, 'auto')):
                    keys[0].type = sa.Integer()
        built[0].metadata.create_all(engine, tables=built)
        return engine


def register_mariadb_collation_shims(engine):
    """Teach sqlite the MariaDB collations our column definitions name.

    sqlite refuses to create a table naming a collation it does not know.
    utf8mb4_nopad_bin compares bytes, which for UTF-8 is code point order,
    which is how Python compares strings. This is enough to build the
    table; only a live test shows what MariaDB does with the collation.
    """
    @sa.event.listens_for(engine, 'connect')
    def _on_connect(dbapi_connection, _record):
        dbapi_connection.create_collation(
            'utf8mb4_nopad_bin', lambda a, b: (a > b) - (a < b))


def register_mariadb_json_shims(engine):
    """Teach sqlite the MariaDB functions the coalescing queries use.

    The queries are written for MariaDB and call JSON_LENGTH,
    JSON_UNQUOTE and UNIX_TIMESTAMP, none of which sqlite has -- its
    JSON1 extension spells the first ``json_array_length`` and has no
    need of the second. Registering shims lets the *production
    statement* run here unmodified, which is the only way a test can
    prove the join matches. Rewriting the query for sqlite would prove
    nothing about the query that actually ships.
    """
    @sa.event.listens_for(engine, 'connect')
    def _on_connect(dbapi_connection, _record):
        def json_length(doc, path=None):
            if doc is None:
                return None
            value = json.loads(doc)
            if path is not None:
                # Only the '$.key' form is used by these queries.
                value = value.get(path[2:]) if isinstance(value, dict) else None
            if value is None:
                return None
            return len(value)

        def json_unquote(value):
            # MariaDB's JSON_EXTRACT yields a quoted JSON scalar which
            # JSON_UNQUOTE strips; sqlite's already yields the bare
            # value, so tolerate both.
            if value is None or not isinstance(value, str):
                return value
            if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
                return json.loads(value)
            return value

        def unix_timestamp(value=None):
            # The fold stamps update_time with MariaDB's
            # UNIX_TIMESTAMP(NOW(6)); sqlite has neither function. The
            # value is not what these tests assert on, only that the
            # UPDATE runs, so a fixed stamp is enough.
            return 1_750_000_000.0

        dbapi_connection.create_function('json_length', -1, json_length)
        dbapi_connection.create_function('json_unquote', 1, json_unquote)
        dbapi_connection.create_function('unix_timestamp', -1, unix_timestamp)
