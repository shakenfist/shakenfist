# Copyright 2026 Michael Still and contributors
"""The storage directories a daemon pass needs, and what to say when one is gone.

``os.makedirs(path, exist_ok=True)`` is a provisioning call. Used as an
existence check on a per-pass path it does two jobs badly: it collapses
three very different states into one ``FileExistsError`` -- somebody left
a regular file where a directory belongs, the path is a dangling symlink,
or the filesystem under it is dead and ``stat()`` no longer answers -- and
it reports all three by raising into a catch-all handler, which means a
full traceback naming ``makedirs`` once per pass for as long as the fault
lasts. Issue 5285 was the third case, an XFS log shutdown after a disk
left the bus, and sf-resources and sf-cleaner between them logged 3,418
identical tracebacks in the hour before the host was powered off.

So this module separates the two jobs. :func:`describe_path` *names* which
of those states a path is in, and :class:`StorageDirectories` provisions a
merely-absent directory, reports anything else once per change rather than
once per pass, and answers its caller with a bool instead of an exception
-- because a pass which cannot reach its storage has a decision to make,
not an error to re-raise.

Related, and deliberately not the same thing: ``shakenfist/resource_health.py``
probes these same paths under a deadline on sf-resources' health thread to
drive ``node.state``, and that is the durable, node-level verdict an
operator acts on. This is only what one daemon does about its own next
pass, so it is cheap, synchronous, and has no opinion about node state.
"""

import os
import stat as stat_module

from shakenfist_utilities import logs  # noreorder


LOG, _ = logs.setup(__name__)


#: What describe_path() says about a usable directory. Callers compare
#: against this rather than testing truthiness: every other answer is a
#: fault which has a name.
USABLE = 'a directory'

#: A path which is simply not there yet. The one fault
#: StorageDirectories.ensure() repairs rather than reports, because a
#: subdirectory nothing has needed yet is not a disk failure.
ABSENT = 'absent'

#: The file types which are not directories, named rather than rendered
#: as a mode string, because "a regular file" and "a block device" are
#: different conversations with an operator.
_FILE_TYPES = {
    stat_module.S_IFREG: 'a regular file',
    stat_module.S_IFBLK: 'a block device',
    stat_module.S_IFCHR: 'a character device',
    stat_module.S_IFIFO: 'a named pipe',
    stat_module.S_IFSOCK: 'a socket',
}


def _os_error_description(what: str, e: OSError) -> str:
    # The errno as well as its text: "unstatable (Input/output error, errno
    # 5)" is the signature of a filesystem which has shut down, and an
    # operator correlating against the kernel log needs the number.
    return f'{what} ({e.strerror or e}, errno {e.errno})'


def describe_path(path: str) -> str:
    """Describe what is at `path`, in terms which tell the faults apart.

    Returns :data:`USABLE`, :data:`ABSENT`, or a short phrase naming the
    fault: a dangling symlink and its target, the file type found where a
    directory belongs, or the errno ``stat()`` refused with. Never raises --
    an unreachable path is a description, not an exception.
    """
    try:
        st = os.stat(path)
    except FileNotFoundError:
        # os.stat() follows symlinks and os.path.islink() does not, so this
        # is where a symlink pointing at nothing lands.
        if os.path.islink(path):
            try:
                return f'a dangling symlink to {os.readlink(path)}'
            except OSError:
                return 'a dangling symlink with an unreadable target'
        return ABSENT
    except OSError as e:
        # The dead store: a filesystem which has shut down answers EIO even
        # for stat, and a device which has left the bus answers ENODEV or
        # ENXIO. This is the case which is a disk and not a tidiness problem.
        return _os_error_description('unstatable', e)

    if stat_module.S_ISDIR(st.st_mode):
        return USABLE

    kind = _FILE_TYPES.get(
        stat_module.S_IFMT(st.st_mode),
        f'mode {stat_module.filemode(st.st_mode)}')
    if os.path.islink(path):
        kind += ' reached through a symlink'
    return f'{kind} where a directory belongs'


class StorageDirectories:
    """Provision a daemon's storage directories, and report a broken one once.

    One instance per daemon, held across passes: the memo of what was last
    said about each path is the whole mechanism which turns "once per pass"
    into "once per change". A recovery is reported too, so the log says when
    the fault ended as well as when it began -- but only for a path which was
    reported broken, so a healthy daemon is silent.

    Not thread safe, and does not need to be: each instance lives on the one
    loop which uses it.
    """

    def __init__(self) -> None:
        self._reported: dict[str, str] = {}

    def _provision(self, path: str) -> str:
        """Describe `path`, creating it if it is merely absent.

        Reports nothing: a public method makes exactly one report per call,
        from one description, so that a path cannot be said to have recovered
        and then failed within the same call -- which would be a flood again,
        two lines a pass instead of one.
        """
        description = describe_path(path)
        if description != ABSENT:
            return description
        try:
            os.makedirs(path, exist_ok=True)
        except OSError as e:
            # The guard sits where the exception is raised: between the stat
            # above and this line another process can create the path as a
            # file, or the filesystem can stop answering, and either is this
            # path's answer rather than the pass's.
            return _os_error_description('uncreatable', e)
        # makedirs(exist_ok=True) returns without raising only when the path
        # is a directory -- provisioning is the one job it does well -- so
        # there is nothing to re-probe. A path replaced by something else
        # immediately afterwards is caught by the next pass.
        return USABLE

    def ensure(self, path: str) -> bool:
        """Is `path` a usable directory, creating it if it is merely absent?

        True when the caller may use it. False, with the diagnosis logged once
        per change, when it is anything else -- the caller then skips the work
        which needed that path.
        """
        description = self._provision(path)
        self._report(path, description)
        return description == USABLE

    def statvfs(self, path: str) -> os.statvfs_result | None:
        """``os.statvfs(path)`` for a usable directory, otherwise None.

        The same treatment extended to the call the caller was going to make
        anyway, because a filesystem can stop answering between the stat and
        the statvfs, and a caller which wanted a number has no more use for an
        exception here than it had there.
        """
        description = self._provision(path)
        result = None
        if description == USABLE:
            try:
                result = os.statvfs(path)
            except OSError as e:
                description = _os_error_description('unstatable', e)
        self._report(path, description)
        return result

    def _report(self, path: str, description: str) -> None:
        previous = self._reported.get(path)
        if previous == description:
            return
        self._reported[path] = description

        if description == USABLE:
            # Nothing is said about a path which has always been fine; a
            # recovery line only means anything against a failure line.
            if previous is not None:
                LOG.with_fields({'path': path}).info(
                    f'Storage path {path} is usable again')
            return

        LOG.with_fields({'path': path, 'state': description}).error(
            f'Storage path {path} is unusable: it is {description}')
