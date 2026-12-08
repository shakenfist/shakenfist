# Copyright 2026 Michael Still and contributors

"""Pin ARCHITECTURE.md's daemon table to the daemons we actually ship.

Issue #5229: the table in System Components listed nine daemons when the
tree ran thirteen. `sf-nodelock`, `sf-sidechannel`, `sf-sentinel-first`
and `sf-sentinel-last` were all missing, so anyone counting daemons from
the architecture map -- which is exactly what that map is for -- got the
wrong number, and the two sentinels that order a node's start and stop
appeared nowhere at all.

The root cause is that the table is hand-maintained prose about a list
the packaging already holds. A daemon arrives as a console script in
pyproject.toml and a unit in the node role; nothing made the map's
author also add a row, and nothing failed when they did not. So derive
it: every console script whose target is a `shakenfist.daemons.*` module
must have a row, and every row must be a daemon we ship.

`sf-api` is the one row with no console script behind it, because it is
gunicorn over `shakenfist.external_api` rather than a `main()` of its
own. It is named here so the check stays exhaustive in both directions
rather than excusing any row it cannot explain.

Two names in `Node.VALID_DAEMONS` are deliberately absent from the
table and from this test: `eventlog` and `checksums` are vestigial
daemon-state keys with no module behind them, so the pyproject
derivation does not produce them.
"""

import os
import re
import tomllib

from shakenfist.tests import base


#: Daemons which are deployed but have no console script, with why. A
#: row in the table must be one of these or a `shakenfist.daemons.*`
#: console script.
SCRIPTLESS_DAEMONS = {
    'sf-api': 'gunicorn over shakenfist.external_api, not a main() of its own',
}

#: A row of the daemon table: the daemon name in backticks in the first
#: cell. Deliberately anchored on the table's shape, so a restructure
#: that drops the rows fails here instead of passing vacuously.
_ROW = re.compile(r'^\|\s*`(sf-[a-z-]+)`\s*\|')


def _root():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.dirname(os.path.dirname(here))


def _shipped_daemons():
    """Every daemon name we ship, from the packaging rather than prose."""
    with open(os.path.join(_root(), 'pyproject.toml'), 'rb') as f:
        scripts = tomllib.load(f)['project']['scripts']

    daemons = {
        script for script, target in scripts.items()
        if script.startswith('sf-')
        and target.split(':')[0].startswith('shakenfist.daemons.')}
    return daemons | set(SCRIPTLESS_DAEMONS)


def _tabled_daemons():
    """The daemons ARCHITECTURE.md's Daemons table lists."""
    rows = []
    in_section = False
    with open(os.path.join(_root(), 'ARCHITECTURE.md'), encoding='utf-8') as f:
        for line in f:
            if line.startswith('### Daemons'):
                in_section = True
                continue
            if in_section and line.startswith('#'):
                break
            if in_section:
                match = _ROW.match(line)
                if match:
                    rows.append(match.group(1))
    return rows


class ArchitectureDaemonTableTestCase(base.ShakenFistTestCase):
    def test_the_table_lists_every_daemon_we_ship(self):
        missing = sorted(_shipped_daemons() - set(_tabled_daemons()))
        self.assertEqual(
            [], missing,
            'ARCHITECTURE.md\'s Daemons table does not mention %s. A new '
            'daemon needs a row there as well as a console script and a '
            'systemd unit.' % ', '.join(missing))

    def test_the_table_lists_nothing_we_do_not_ship(self):
        extra = sorted(set(_tabled_daemons()) - _shipped_daemons())
        self.assertEqual(
            [], extra,
            'ARCHITECTURE.md\'s Daemons table lists %s, which is not a '
            'console script in pyproject.toml. Either the daemon has been '
            'retired, or it belongs in SCRIPTLESS_DAEMONS with a reason.'
            % ', '.join(extra))

    def test_the_table_is_still_being_read(self):
        # Both assertions above are set differences, and both pass when
        # the table and the derivation are empty together. The table is
        # found by a heading and its rows by a regex, either of which a
        # reformat could silently break, so check that each side really
        # produced something and that the rows are unique.
        rows = _tabled_daemons()
        self.assertNotEqual([], rows, 'No daemon table rows were found in '
                            'ARCHITECTURE.md; the heading or the row format '
                            'this test reads has changed.')
        self.assertEqual(sorted(set(rows)), sorted(rows),
                         'A daemon is listed twice in the table: %s' % rows)
        self.assertIn('sf-database', _shipped_daemons(),
                      'No console scripts for daemons were found in '
                      'pyproject.toml; the derivation has broken.')
