# Copyright 2026 Michael Still and contributors
"""Parse a caller supplied file mode into the bits the agent applies.

A file mode arrives from the REST API as a string, and the agent is sent
the numeric mode as an int32 which it hands to ``os.chmod()`` unchanged.
Both ends of that have a published meaning and they used to disagree:
the API's ``mode`` is documented as symbolic or numeric, and a numeric
mode means octal everywhere a person meets one -- ``chmod 644``,
``0o644``, ``symbolicmode.chmod()``'s own digit string -- while the two
``int()`` calls which read it, one in the API and one in the sidechannel
dispatcher, read base ten. ``644`` therefore asked for ``0o1204``: the
sticky bit and permissions nobody named.

So a digit string is octal here, and this is the only place which
decides that. The API validates a request through this function and
stores what it returns, and the dispatcher runs the stored value back
through it -- an int passes straight through, so an operation queued by
an older API server with a string mode still resolves the same way as
one queued today.
"""

import re
from typing import Any

import symbolicmode


#: A numeric mode: one to four octal digits, optionally with the ``0o``
#: Python and C spell octal with. Four digits because a mode is twelve
#: bits, which is also what keeps the agent's int32 ``mode`` field in
#: range and a long digit string from reaching it.
_NUMERIC_MODE = re.compile(r'^(0[oO])?[0-7]{1,4}$')

#: ``0o7777``, the setuid, setgid and sticky bits plus rwx for user,
#: group and other. Nothing above this is a permission.
MAX_MODE = 0o7777


def parse_mode(mode: Any) -> int:
    """Return the numeric mode a caller's mode string asks for.

    A string of octal digits is read as octal, anything else is read as
    a symbolic mode, and an int or float is already numeric and is used
    as it stands. Raises ValueError, with a message written for the
    caller who sent the mode, if it is none of those.
    """
    if isinstance(mode, bool) or not isinstance(mode, (str, int, float)):
        raise ValueError('a mode must be a string')

    if isinstance(mode, (int, float)):
        numeric = int(mode)

    elif _NUMERIC_MODE.match(mode.strip()):
        # int() takes the 0o prefix when the base agrees with it.
        numeric = int(mode.strip(), 8)

    else:
        # symbolic_to_numeric_permissions() raises for some malformed
        # instructions, but returns zero for a string it recognised
        # nothing in at all -- 'nonsense' and '33188' both arrive here
        # as zero rather than as an exception. The dispatcher has always
        # refused a zero from this parse as undecodable, so refuse it
        # here as well, where the caller can be told. The umask is the
        # server's, as it has always been for a mode like '+x' which
        # names no user: this evaluation decides whether the mode is
        # usable, and the dispatcher's decides what the agent receives.
        numeric = symbolicmode.symbolic_to_numeric_permissions(mode)
        if not numeric:
            raise ValueError(
                'a mode is octal digits (644) or symbolic (ugo+r)')

    if not 0 <= numeric <= MAX_MODE:
        raise ValueError('a mode must be between 0 and %s' % oct(MAX_MODE))
    return numeric
