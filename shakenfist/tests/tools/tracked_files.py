# Copyright 2026 Michael Still and contributors

"""The files a whole-tree guard is entitled to read.

A guard which scans the repository for a phrase -- a credential, a
claim a comment must not make -- has to agree with git about what the
repository is. `os.walk()` does not: it reads build output too, and
`tox -edocs` writes 223 MB of rendered HTML to `site/`, which quotes
every page back with mkdocs' heading anchors wrapped around the prose.
That made `test_network_node_not_elected.py` fail on its own
documentation: the anchor id of the heading which says that the role is
*not* elected, butted against the sentence beneath it. So the suite
passed only while nobody had built the documentation (issue #5418).

Pruning a directory list per guard does not fix that, because the
build output a developer has is whatever they last ran, and the one
authority on which of it is generated is `.gitignore`. So the listing
comes from git, which reads `.gitignore` for us, and the hand-kept
directory list survives only for the walk below.

Untracked files count. A phrase written into a new file which has not
been `git add`ed yet is exactly the one a guard needs to catch, so the
listing is `--cached --others --exclude-standard`: everything git
would show, minus what it is told to ignore.

The fallback walk is for a root which is not a checkout -- a tempdir
built by a test, a tarball of the source -- rather than for a machine
without git. A guard reporting on generated text is a false alarm; a
guard which silently read nothing is worse, and each caller asserts a
floor on the files it saw for that reason.
"""

import os
import subprocess


def _git_listing(root):
    """Every path git would show under root, or None if it cannot say."""
    try:
        listing = subprocess.run(
            ['git', '-C', root, 'ls-files', '-z', '--cached', '--others',
             '--exclude-standard'],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return listing.stdout.decode(errors='replace').split('\0')


def _walk_files(root, skip_directories):
    """Every path under root, found without git."""
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in skip_directories]
        for filename in filenames:
            found.append(os.path.relpath(
                os.path.join(dirpath, filename), root))
    return found


def tracked_files(root, skip_directories=()):
    """Paths, relative to root, of the files a guard should read.

    `skip_directories` prunes the fallback walk, and also filters the
    git listing: an untracked directory nobody thought to ignore --
    `node_modules` is the one which exists -- is listed file by file,
    and is no more ours than `site/` is.

    A tracked path which is not a readable regular file today is
    dropped: deleted but still in the index, a symlink, a submodule.
    """
    skip = set(skip_directories)
    listing = _git_listing(root)
    if listing is None:
        listing = _walk_files(root, skip)

    found = []
    for relative in listing:
        if not relative:
            continue
        if skip.intersection(relative.split(os.sep)[:-1]):
            continue
        path = os.path.join(root, relative)
        if os.path.islink(path) or not os.path.isfile(path):
            continue
        found.append(relative)
    return sorted(set(found))


def make_checkout(root, files):
    """Write files, as {relative path: content}, into a git checkout at root.

    A fixture rather than part of the listing above, and shared because
    the guards which use that listing are testing git's opinion of a
    tree and so each need a tree it has one about. Nothing is
    committed: `ls-files` reads the index, so `git add` is enough, and
    a commit would need an author identity a runner may not have
    configured.
    """
    subprocess.run(['git', 'init', '-q', root], check=True)
    for relative, content in files.items():
        path = os.path.join(root, relative)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(content)
    subprocess.run(['git', '-C', root, 'add', '-A'], check=True)
    return root
