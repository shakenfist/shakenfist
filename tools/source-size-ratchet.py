#!/usr/bin/env -S python3 -I

"""Stop long source files, and long comment blocks, from growing silently.

A ratchet on the length of source files and of their comment blocks.
Every copy is tools/source-size-ratchet.py, verbatim from
templates/source-size-ratchet/ in shakenfist/development. It never
forces a file to be split or a comment cut. A file or block over its
threshold may stay exactly as long as it is for ever; what it may not
do is grow far, or a new one cross the threshold, without a pull
request saying so in a place a reviewer cannot scroll past -- a
one-line edit to a baseline. How far is HEADROOM_PERCENT. The baseline,
below, says why it is not zero. Comment blocks, below, says how blocks
are found.

What is counted. Every file `git ls-files` reports whose name ends in
one of SOURCE_EXTENSIONS, so untracked trees (target/, .cargo-cache/,
virtualenvs) are never seen. A path that is not a regular file in the
working tree -- deleted but still tracked, a symlink, a submodule -- is
skipped. Lines are what `wc -l` reports, plus one for a non-empty file
whose last line has no newline. A path holding a line break is counted
like any other, but cannot be written to the baseline, so if it is over
the threshold the tool fails (exit 2) and asks for it to be renamed or
excluded.

What is not counted. BUILTIN_EXCLUDES, the handful of generated shapes
that are nobody's review unit anywhere, and then the repository's own
optional tools/source-size-exclude: one glob per line, matched against
the repository-relative path with fnmatch (so `*` crosses `/`), with
whole-line `#` comments and blank lines ignored. A pattern that matches
a leading directory of a path excludes the whole tree beneath it, with
or without a trailing `/`; with one, it only ever matches a directory.
Patterns are anchored at the repository root, unlike .gitignore:
`vendor/` matches vendor/x.py but not sub/vendor/x.py, for which write
`*/vendor/` or the full path. Give every line a comment saying why that
tree is not reviewed here.

The baseline. tools/source-size-baseline holds one `<lines> <path>`
per file over THRESHOLD, sorted by path, under a header this tool
writes. `#` lines and blank lines are ignored when it is read, and are
not preserved when it is rewritten: the reason for an entry belongs in
the pull request that changed it. A missing baseline is an empty one.

An entry is a floor, not the file's length: the check fails only above
the entry plus HEADROOM_PERCENT of it, because an exact entry is a merge
conflict between any two pull requests that grow the file. The check
names every file inside the band on every run, and --update never
spends it. README.md, Headroom, has the reasoning and the measurements.

Comment blocks. Every tracked file whose extension is in
COMMENT_MARKERS -- the source extensions but .css, which has no line
comment, plus shell, YAML, TOML and .cfg -- is also searched for
comment blocks, in the same read that counts its lines. A line is a
comment line when, after its indent, it begins with its file's marker:
`#`, or `//` but not a `///` or `//!` doc comment, though a `////`
ruler is one; a first line beginning `#!` is a shebang, not a comment.
A block is a run of comment lines with no code line between them. Blank
lines neither end a block nor count towards it, so a file of nothing
but comments is one block. A block longer than BLOCK_THRESHOLD lines is
oversize, and a file's entry is two numbers: the total length of its
oversize blocks and the length of its longest. Either rising past its
entry fails, so one block cannot grow by another paying for it.

The detector matches bytes at the start of a line and parses nothing
else. A marker after code, in a string or in a URL never makes a
comment line. A line that begins with the marker inside a heredoc, a
YAML block scalar or a multi-line string is counted though it is not a
comment. Block comments, docstrings, doc comments and `;` comments in
.cfg are not counted. Files with no extension are not read, as for
the length count. A false positive is stable: the baseline is written
by the same detector, so its entry already holds it.

The comment baseline. tools/comment-block-baseline holds one
`<total> <longest> <path>` per file with an oversize block, read and
written as the length baseline is, under a header of its own. Its
exclusions are tools/comment-block-exclude, in the format above but
applied to the comment pass alone, so a generated tree wants a pattern
in each file. An absent comment baseline means the repository has not
adopted the comment ratchet: the check notes how many oversize blocks
there are and passes. Once the file exists, even holding only its
header, it is enforced.

Hostile checkouts. The tree is pull request content, so the baselines,
the exclude files and tools/ itself must each be absent or a real file
or directory: a symlink, FIFO or device in their place is a tool
failure, never followed. A baseline is written through a temporary
file renamed into place. Paths and patterns are printed escaped when
they hold anything unprintable or begin with `::`, after any leading
whitespace, so a file name cannot write control sequences or workflow
commands into a CI log. Run
it with `python3 -I`, as the shebang and the pre-commit hook do, so a
module planted beside it in tools/ cannot shadow the standard library.

Modes:

  (default)  Exit 1 if a file over a threshold is not in that
             baseline, or either of its numbers is above its entry
             plus that baseline's headroom.
             An entry higher than its file, or for a file that is
             gone or now under the threshold, is not a failure; it is
             noted, and --update tightens it.
  --update   Rewrite each baseline that exists downwards only: lower
             each number that shrank, drop files now at or under the
             threshold, gone, or excluded. It never raises a number or
             adds a file, because that hand edit is the decision a
             reviewer is meant to see, and leaves a baseline untouched
             when there is nothing in it to tighten. An entry a file
             has grown past but not out of is not tightened either,
             because that would spend the headroom. It never creates
             the comment baseline. It still exits 1 if anything grew.
  --init [both|comments|length]
             Write the named baseline from scratch from the current
             tree, or both when none is named, leaving the other as it
             is. For adopting the tool, or its comment half, not for
             making a failure go away.
  --report   List every oversize comment block as `<path>:<line>
             <length>`, longest first, reading neither baseline. It
             exits 0 whenever it produced the listing, oversize blocks
             or none, and 2 only when the tool failed.

Exit status: 0 clean, 1 a file grew past a baseline, 2 the tool could
not do its job (not a git repository, git failed, a malformed baseline,
a baseline or exclude file that is not a regular file).
A tool failure is never reported as a size violation.

THRESHOLD, BLOCK_THRESHOLD and HEADROOM_PERCENT are constants rather than
flags on purpose: every copy of this file is meant to be
byte-identical to the template, so that one review of it covers the
fleet.
"""

import argparse
import collections
import fnmatch
import os
import re
import stat
import subprocess
import sys
import tempfile

#: A file longer than this many lines is oversize. 1,500 is the line
#: above which the source-file-size shared block says a file wants a
#: stated reason to stay whole, so the baseline is exactly the list of
#: files that owe one.
THRESHOLD = 1500

#: A comment block longer than this many comment lines is oversize: the
#: figure the comment-proportion shared block gives for a block that
#: wants a reason.
BLOCK_THRESHOLD = 15

#: How far a file may grow past its length entry before the check
#: fails: a whole percentage of the entry, truncated. Only the length
#: baseline takes it; a proportional band on a comment block is worth
#: about a line, which buys no relief and blurs a sharp check. The
#: module docstring says why the band exists and README.md, Headroom,
#: has the measurements behind 5%.
HEADROOM_PERCENT = 5

#: Hand-written source in the languages the fleet uses. Anything else
#: -- markdown, data, lock files, configuration -- is not counted, and
#: neither is a file with no extension, such as a script known only by
#: its shebang: telling those from data would mean reading every
#: tracked file. Widen this when a repository adopts another language;
#: every copy is the template, so the whole fleet gets it at once.
SOURCE_EXTENSIONS = ('.c', '.cc', '.cjs', '.cpp', '.css', '.cts', '.cxx', '.go', '.h', '.hh', '.hpp', '.js',
                     '.jsx', '.mjs', '.mts', '.py', '.rs', '.sh', '.ts', '.tsx')

#: (marker, prefixes of it that are not comments, prefixes of those that
#: are comments again) for line comments. `///` and `//!` are doc
#: comments, API documentation with norms of its own; a `////` ruler is
#: not one, in Rust or anywhere else, and must not split a block.
HASH = (b'#', (), ())
SLASHES = (b'//', (b'///', b'//!'), (b'////',))

#: The comment pass's own scope, kept apart from SOURCE_EXTENSIONS
#: because the source-size-ratchet audit reads that tuple to decide
#: whether a repository has source to measure at all; widening it would
#: put repositories of configuration under the length ratchet.
COMMENT_MARKERS = {
    '.bash': HASH, '.cfg': HASH, '.py': HASH, '.sh': HASH, '.toml': HASH, '.yaml': HASH, '.yml': HASH,
    '.c': SLASHES, '.cc': SLASHES, '.cjs': SLASHES, '.cpp': SLASHES, '.cts': SLASHES, '.cxx': SLASHES,
    '.go': SLASHES, '.h': SLASHES, '.hh': SLASHES, '.hpp': SLASHES, '.js': SLASHES, '.jsx': SLASHES,
    '.mjs': SLASHES, '.mts': SLASHES, '.rs': SLASHES, '.ts': SLASHES, '.tsx': SLASHES,
}

#: How many bytes after its indent decide what a line is.
PREFIX = max(len(p) for marker, excluded, readmitted in COMMENT_MARKERS.values()
             for p in (marker, *excluded, *readmitted))

#: How much of a file one read takes.
READ_SIZE = 1 << 20

#: Generated shapes that are never a review unit in any repository.
#: Lock files need no entry: no lock file has a source extension.
BUILTIN_EXCLUDES = (
    # protoc's Python output; reviewed as the .proto it came from.
    '*_pb2.py',
    # protoc's gRPC stubs for Python; same reason.
    '*_pb2_grpc.py',
    # protoc's Go output; same reason.
    '*.pb.go',
    # Minified bundles; machine output, one enormous line or many.
    '*.min.js',
    # Minified stylesheets; same reason.
    '*.min.css',
)

BASELINE = os.path.join('tools', 'source-size-baseline')
EXCLUDE = os.path.join('tools', 'source-size-exclude')
COMMENT_BASELINE = os.path.join('tools', 'comment-block-baseline')
COMMENT_EXCLUDE = os.path.join('tools', 'comment-block-exclude')
SELF = os.path.join('tools', 'source-size-ratchet.py')

HEADER = f"""\
# Source files over the {THRESHOLD:,}-line threshold, one "<lines> <path>"
# per line, sorted by path. Written by {SELF}, which fails
# when a file over the threshold is missing from this list or is more than
# {HEADROOM_PERCENT}% longer than its entry here.
#
# An entry is a floor with {HEADROOM_PERCENT}% of headroom above it, not the file's
# length, so growing a file a little needs no edit here, and two pull
# requests that both grow one file do not conflict over this line.
#
# Shrinking a file needs no edit by hand: `{SELF} --update`
# lowers entries and drops files that fell under the threshold, and never
# raises one. Raising an entry or adding a file is a deliberate hand edit:
# make it in the pull request that takes the file past its headroom, and
# say in the pull request description why the file should grow rather than
# split. Comments here are not preserved when the tool rewrites this file.
"""

COMMENT_HEADER = f"""\
# Source files with a comment block over {BLOCK_THRESHOLD} lines, one
# "<total> <longest> <path>" per line, sorted by path: the total length of
# the file's oversize blocks and the length of its longest. Written by
# {SELF}, which fails when such a file is missing from
# this list or either of its numbers is above its entry here.
#
# Shrinking needs no edit by hand: `{SELF} --update`
# lowers numbers and drops files with no oversize block left, and never
# raises one. Raising a number or adding a file is a deliberate hand edit:
# make it in the pull request that grows the block, and say in the pull
# request description why it should stay that long.
# Comments here are not preserved when the tool rewrites this file.
"""

#: A baseline file: its --init name, its path, its header, its pass's
#: exclude file, an entry's pattern and that pattern as an error names
#: it, what a file dropped from it has become, and how far past an
#: entry its pass tolerates growth.
Baseline = collections.namedtuple('Baseline', 'name path header exclude entry form left headroom')

LENGTH = Baseline('length', BASELINE, HEADER, EXCLUDE, re.compile(r'^([0-9]+) (.+)$'), '<lines> <path>',
                  f'{THRESHOLD:,} lines or fewer', HEADROOM_PERCENT)
COMMENTS = Baseline('comments', COMMENT_BASELINE, COMMENT_HEADER, COMMENT_EXCLUDE,
                    re.compile(r'^([0-9]+) ([0-9]+) (.+)$'), '<total> <longest> <path>',
                    f'with no comment block over {BLOCK_THRESHOLD} lines', 0)

#: What the walk found: {path: lines} from the length pass, {path:
#: [(first line, length)]} of oversize comment blocks from the comment
#: pass, and each pass's exclude patterns that matched nothing in scope.
Measurement = collections.namedtuple('Measurement', 'counts unused blocks comment_unused')

#: How much of a malformed baseline line an error message quotes.
EXCERPT = 80


class ToolError(Exception):
    """The tool could not do its job, as opposed to finding a file too long."""


def shown(text):
    """Text safe to print: as it is if printable, else escaped with ascii().

    Paths are pull request content. A name with a control character, an
    undecodable byte (which os.fsdecode leaves as a lone surrogate that
    cannot be encoded for output) or a leading `::` (a workflow command
    in a GitHub Actions log) is shown as a quoted escape instead. The
    runner trims leading whitespace before it looks for a command, and
    paths are printed indented, so `::` after spaces counts as leading.
    """
    if text.isprintable() and not text.lstrip().startswith('::'):
        return text
    return ascii(text)


def git(*args):
    """Run git and return its stdout as bytes, raising ToolError on failure."""
    try:
        result = subprocess.run(['git', *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as e:
        raise ToolError(f'could not run git: {e}')
    if result.returncode != 0:
        err = shown(result.stderr.decode('utf-8', 'replace').strip())
        raise ToolError(f'git {" ".join(args)} failed ({result.returncode}): {err}')
    return result.stdout


def count_lines(f):
    """Lines of an open binary file as wc -l counts them, plus one for an unterminated last line."""
    lines = 0
    last = b'\n'
    while chunk := f.read(READ_SIZE):
        lines += chunk.count(b'\n')
        last = chunk[-1:]
    if last != b'\n':
        lines += 1
    return lines


def line_starts(f):
    """The first PREFIX bytes after the indent of each line of an open binary file.

    Read in chunks, and of a line that spans chunks only those bytes are
    carried, so one enormous line costs no more memory than a read. An
    unterminated last line is yielded like any other; a blank line is b''.
    """
    head = b''
    pending = False
    while chunk := f.read(READ_SIZE):
        pieces = chunk.split(b'\n')
        for piece in pieces[:-1]:
            yield (head + piece[:PREFIX])[:PREFIX] if head else piece.lstrip()[:PREFIX]
            head = b''
        tail = pieces[-1]
        head = (head + tail[:PREFIX])[:PREFIX] if head else tail.lstrip()[:PREFIX]
        pending = bool(tail)
    if pending:
        yield head


def scan(path, marker):
    """(lines, [(first line, length)] of each oversize comment block) for one file, from one read.

    lines is what count_lines() returns. marker is a COMMENT_MARKERS value,
    or None to count lines alone. Bytes are matched, never decoded, so an
    undecodable byte cannot fail the read.
    """
    with open(path, 'rb') as f:
        if marker is None:
            return count_lines(f), []
        opener, excluded, readmitted = marker
        shebang = f.read(2) == b'#!'
        f.seek(0)
        blocks = []
        number = start = length = 0
        for number, text in enumerate(line_starts(f), start=1):
            if (text.startswith(opener) and (not text.startswith(excluded) or text.startswith(readmitted))
                    and not (number == 1 and shebang)):
                if not length:
                    start = number
                length += 1
            elif text:
                if length > BLOCK_THRESHOLD:
                    blocks.append((start, length))
                length = 0
        if length > BLOCK_THRESHOLD:
            blocks.append((start, length))
        return number, blocks


def is_regular(path):
    """True for a regular file, False if absent, ToolError for anything else.

    path is tools/<name>, relative to the repository top level, and both
    components are pull request content, so both are lstat'd: a symlink
    in place of either is refused rather than followed out of the tree,
    and a FIFO or device is refused rather than read until it hangs or
    exhausts memory. Checking each component is simpler and stricter
    than resolving the path and asking whether it stayed in the tree,
    which would still have to reject special files separately.
    """
    for name, wanted, kind in ((os.path.dirname(path), stat.S_ISDIR, 'a directory'),
                               (path, stat.S_ISREG, 'a regular file')):
        try:
            mode = os.lstat(name).st_mode
        except FileNotFoundError:
            return False
        except OSError as e:
            raise ToolError(f'could not inspect {name}: {e}')
        if not wanted(mode):
            raise ToolError(f'{name} must be {kind}, not a symlink or other special file; refusing to use it')
    return True


def read_text(path):
    """The contents of tools/<name>, or None if it is absent."""
    if not is_regular(path):
        return None
    try:
        with open(path, encoding='utf-8', errors='surrogateescape', newline='') as f:
            return f.read()
    except OSError as e:
        raise ToolError(f'could not read {path}: {e}')


def read_excludes(path):
    """The exclusion patterns in tools/<name>, in file order."""
    text = read_text(path)
    if text is None:
        return []
    patterns = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        patterns.append(line)
    return patterns


def pattern_matches(pattern, path):
    """Whether one exclusion pattern covers a repository-relative path.

    The whole path is tried, then each leading directory, so that a
    pattern naming a directory excludes everything beneath it. A
    trailing `/` restricts the pattern to directories. Every candidate
    starts at the repository root, so patterns are root-anchored.
    """
    if pattern.startswith('./'):
        pattern = pattern[2:]
    pattern = pattern.lstrip('/')
    directory_only = pattern.endswith('/')
    pattern = pattern.rstrip('/')
    if not pattern:
        return False
    parts = path.split('/')
    candidates = ['/'.join(parts[:i]) for i in range(1, len(parts))]
    if not directory_only:
        candidates.append(path)
    return any(fnmatch.fnmatchcase(c, pattern) for c in candidates)


def refuse_line_breaks(path, exclude):
    """ToolError for an oversize path that holds a line break, which no baseline can hold."""
    if '\n' in path or '\r' in path:
        raise ToolError(f'tracked path {shown(path)} is over the threshold and contains a line break, '
                        f'which the baseline cannot hold; rename it or exclude it in {exclude}')


def measure():
    """Measure every tracked file in either pass's scope, reading each once, into a Measurement."""
    excludes = read_excludes(EXCLUDE)
    comment_excludes = read_excludes(COMMENT_EXCLUDE)
    used = set()
    comment_used = set()
    counts = {}
    blocks = {}
    listed = git('ls-files', '-z').split(b'\0')
    for path in sorted({os.fsdecode(p) for p in listed if p}):
        sized = path.endswith(SOURCE_EXTENSIONS)
        marker = COMMENT_MARKERS.get(os.path.splitext(path)[1])
        # Each pass tries its own patterns, on its own scope, before the
        # built-in ones, so that a pattern covering only generated files
        # still counts as used rather than being reported as matching
        # nothing.
        if sized:
            hits = [p for p in excludes if pattern_matches(p, path)]
            used.update(hits)
            sized = not hits
        if marker:
            hits = [p for p in comment_excludes if pattern_matches(p, path)]
            comment_used.update(hits)
            if hits:
                marker = None
        if not sized and not marker:
            continue
        if any(fnmatch.fnmatchcase(path, p) for p in BUILTIN_EXCLUDES):
            continue
        try:
            mode = os.lstat(path).st_mode
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(mode):
            continue
        try:
            lines, found = scan(path, marker)
        except OSError as e:
            raise ToolError(f'could not read {shown(path)}: {e}')
        if sized:
            counts[path] = lines
            if lines > THRESHOLD:
                refuse_line_breaks(path, EXCLUDE)
        if found:
            refuse_line_breaks(path, COMMENT_EXCLUDE)
            blocks[path] = found
    return Measurement(counts, [p for p in excludes if p not in used],
                       blocks, [p for p in comment_excludes if p not in comment_used])


def read_baseline(baseline):
    """A Baseline's file as {path: (numbers)}, or None if it is absent."""
    text = read_text(baseline.path)
    if text is None:
        return None
    entries = {}
    for number, line in enumerate(text.split('\n'), start=1):
        if line.endswith('\r'):
            line = line[:-1]
        if not line.strip() or line.startswith('#'):
            continue
        match = baseline.entry.match(line)
        if not match:
            excerpt = shown(line[:EXCERPT]) + ('...' if len(line) > EXCERPT else '')
            raise ToolError(f'{baseline.path}:{number}: expected "{baseline.form}", got: {excerpt}')
        *numbers, path = match.groups()
        if path in entries:
            raise ToolError(f'{baseline.path}:{number}: {shown(path)} is listed twice')
        entries[path] = tuple(int(n) for n in numbers)
    return entries


def write_baseline(baseline, entries):
    """Write {path: (numbers)} under the Baseline's header, sorted by path.

    A symlink or special file at the destination, or in place of tools/,
    is refused by is_regular. The write then goes to a temporary file
    beside the baseline, renamed over it, so that even a destination
    swapped for a symlink in between is replaced rather than followed.
    """
    # The blank line is a separator between the header and the entries, so
    # an empty baseline must not carry one: a file ending in a blank line is
    # what end-of-file-fixer and every other hygiene hook strips, and the
    # next --init or --update would write it straight back.
    body = ''.join(f'{" ".join(str(n) for n in numbers)} {path}\n' for path, numbers in sorted(entries.items()))
    if body:
        body = '\n' + body
    # Called for its ToolError alone: absent or regular are both fine to
    # write, but a symlink or special file must stop the write here.
    is_regular(baseline.path)
    directory = os.path.dirname(baseline.path)
    try:
        os.makedirs(directory, exist_ok=True)
        fd, temporary = tempfile.mkstemp(dir=directory, prefix=f'.{os.path.basename(baseline.path)}.')
        try:
            # mkstemp creates the file 0600; give it what open() would.
            umask = os.umask(0)
            os.umask(umask)
            os.chmod(temporary, 0o666 & ~umask)
            with open(fd, 'w', encoding='utf-8', errors='surrogateescape', newline='') as f:
                f.write(baseline.header + body)
            os.replace(temporary, baseline.path)
        except BaseException:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise
    except OSError as e:
        raise ToolError(f'could not write {baseline.path}: {e}')


def ceiling(baseline, allowed):
    """An entry's numbers with its baseline's headroom added: what the check actually compares against.

    Integer division truncates, so a headroom worth less than a whole
    line is none at all and a baseline that takes no headroom stays exact.
    """
    return tuple(a + a * baseline.headroom // 100 for a in allowed)


def growth(baseline, current, entries):
    """[(path, numbers, entry or None, ceiling)] for every file with a number above its ceiling."""
    grown = []
    for path, numbers in sorted(current.items()):
        allowed = entries.get(path)
        if allowed is None:
            grown.append((path, numbers, None, None))
        else:
            limit = ceiling(baseline, allowed)
            if any(n > c for n, c in zip(numbers, limit)):
                grown.append((path, numbers, allowed, limit))
    return grown


def consumed(baseline, current, entries):
    """[(path, numbers, entry, ceiling)] for every file above its entry but still inside its headroom."""
    inside = []
    if not baseline.headroom:
        return inside
    for path, numbers in sorted(current.items()):
        allowed = entries.get(path)
        if allowed is None:
            continue
        limit = ceiling(baseline, allowed)
        if (any(n > a for n, a in zip(numbers, allowed))
                and all(n <= c for n, c in zip(numbers, limit))):
            inside.append((path, numbers, allowed, limit))
    return inside


def slack(current, entries):
    """[(path, entry, numbers or None)] for every entry --update would lower or drop."""
    loose = []
    for path, allowed in sorted(entries.items()):
        numbers = current.get(path)
        if numbers is None or any(n < a for n, a in zip(numbers, allowed)):
            loose.append((path, allowed, numbers))
    return loose


def described(numbers):
    """A baseline entry's numbers in words: a length alone, or a comment pair."""
    if len(numbers) == 1:
        return f'{numbers[0]:,}'
    return f'(total {numbers[0]:,}, longest {numbers[1]:,})'


def entries_of(count):
    return f'{count} entr{"y" if count == 1 else "ies"}'


def report_length_growth(baseline, grown):
    print(f'source-size-ratchet: {len(grown)} file(s) over the {THRESHOLD:,}-line threshold '
          f'grew past {BASELINE}:')
    for path, (lines,), allowed, limit in grown:
        if allowed is None:
            print(f'  {shown(path)}: {lines:,} lines, not in the baseline')
        else:
            print(f'  {shown(path)}: {lines:,} lines, baseline {allowed[0]:,}, ceiling '
                  f'{limit[0]:,} ({baseline.headroom}% headroom)')
    print('Each needs one of:')
    print(f'  * shrink it to its ceiling or under (a file with no entry has none: {THRESHOLD:,} lines or fewer); or')
    print(f'  * raise or add its entry in {BASELINE} in this pull request, and say in the')
    print('    pull request description why the file should grow rather than split.')
    print('Deleting a reason to get under the number is not a fix: rationale is worth more than the')
    print('line count. Rewriting a comment to the comment-proportion rule, with its measurements moved')
    print('to docs/ behind a pointer, is not deleting one.')
    if not os.path.lexists(BASELINE):
        print(f'There is no {BASELINE}. When adopting this tool, write one with {SELF} --init.')


def report_comment_growth(grown, blocks):
    print(f'source-size-ratchet: {len(grown)} file(s) with a comment block over {BLOCK_THRESHOLD} lines '
          f'grew past {COMMENT_BASELINE}:')
    for path, numbers, allowed, _ in grown:
        if allowed is None:
            print(f'  {shown(path)}: {described(numbers)}, not in the baseline')
        else:
            print(f'  {shown(path)}: {described(numbers)}, baseline {described(allowed)}')
        for line, length in blocks[path]:
            print(f'    line {line:,}: a block of {length:,} comment lines')
    print('Each needs one of:')
    print('  * rewrite the block to the comment-proportion rule: keep what the code cannot say, move')
    print('    measurements to docs/ behind a pointer and leave history to the commit message --')
    print('    never delete a reason to make a number; or')
    print(f'  * raise or add its entry in {COMMENT_BASELINE} in this pull request, and say in the')
    print('    pull request description why the block should stay that long.')
    print('A commit adding no comment line can fail here too: deleting or moving the code between two')
    print('blocks merges them, and the merged block is measured as one.')


def report_slack(baseline, loose):
    print(f'source-size-ratchet: note: {entries_of(len(loose))} in {baseline.path} '
          f'{"is" if len(loose) == 1 else "are"} looser than the tree (not a failure):')
    for path, allowed, numbers in loose:
        if numbers is None:
            print(f'  {shown(path)}: baseline {described(allowed)}, now excluded, gone, or {baseline.left}')
        else:
            print(f'  {shown(path)}: baseline {described(allowed)}, now {described(numbers)}')
    print(f'Run {SELF} --update to tighten them.')


def report_headroom(baseline, inside):
    print(f'source-size-ratchet: note: {entries_of(len(inside))} in {baseline.path} '
          f'{"has" if len(inside) == 1 else "have"} grown past the entry into the '
          f'{baseline.headroom}% headroom (not a failure):')
    for path, numbers, allowed, limit in inside:
        print(f'  {shown(path)}: {described(numbers)} lines, baseline {described(allowed)}, '
              f'fails above {described(limit)}')
    print('Growth inside the headroom needs no baseline edit; crossing the ceiling does.')


def report_unused(unused, exclude):
    print(f'source-size-ratchet: note: {len(unused)} pattern(s) in {exclude} match no tracked source file:')
    for pattern in unused:
        print(f'  {shown(pattern)}')


def report_not_adopted(blocks):
    count = sum(len(found) for found in blocks.values())
    print(f'source-size-ratchet: note: there is no {COMMENT_BASELINE}, so comment blocks are not enforced '
          f'here; {count} block(s) over {BLOCK_THRESHOLD} lines in {len(blocks)} file(s).')
    print(f'{SELF} --report lists them, and {SELF} --init comments writes the baseline and '
          f'turns enforcement on.')


def ratchet(baseline, entries, current, mode):
    """Compare one existing baseline with the tree, tightening it on --update; return the growth."""
    loose = slack(current, entries)
    tightened = entries
    if mode == 'update':
        tightened = {path: tuple(map(min, allowed, current[path]))
                     for path, allowed in entries.items() if path in current}
        if tightened != entries:
            write_baseline(baseline, tightened)
        if loose:
            print(f'source-size-ratchet: tightened {entries_of(len(loose))} in {baseline.path}')
        else:
            print(f'source-size-ratchet: nothing to tighten in {baseline.path}')
    elif loose:
        report_slack(baseline, loose)
    inside = consumed(baseline, current, tightened if mode == 'update' else entries)
    if inside:
        # Said in --update too: --update does not tighten an entry a
        # file has already grown past, so the note is still true there.
        report_headroom(baseline, inside)
    return growth(baseline, current, entries)


def run(mode, init):
    measured = measure()
    lengths = {path: (lines,) for path, lines in measured.counts.items() if lines > THRESHOLD}
    comments = {path: (sum(n for _, n in found), max(n for _, n in found))
                for path, found in measured.blocks.items()}

    if mode == 'report':
        listing = sorted((-length, path, line) for path, found in measured.blocks.items()
                         for line, length in found)
        for length, path, line in listing:
            print(f'{shown(path)}:{line} {-length}')
        return 0

    if mode == 'init':
        chosen = [(b, current) for b, current in ((LENGTH, lengths), (COMMENTS, comments))
                  if init in ('both', b.name)]
        # Every destination is checked before any is written, so a
        # refusal leaves no half done.
        for baseline, _ in chosen:
            is_regular(baseline.path)
        for baseline, current in chosen:
            write_baseline(baseline, current)
            print(f'source-size-ratchet: wrote {entries_of(len(current))} to {baseline.path}')
        if measured.unused:
            report_unused(measured.unused, EXCLUDE)
        if measured.comment_unused:
            report_unused(measured.comment_unused, COMMENT_EXCLUDE)
        return 0

    status = 0
    grown = ratchet(LENGTH, read_baseline(LENGTH) or {}, lengths, mode)
    if measured.unused:
        report_unused(measured.unused, EXCLUDE)
    if grown:
        report_length_growth(LENGTH, grown)
        status = 1

    entries = read_baseline(COMMENTS)
    if entries is None:
        report_not_adopted(measured.blocks)
        grown = []
    else:
        grown = ratchet(COMMENTS, entries, comments, mode)
    if measured.comment_unused:
        report_unused(measured.comment_unused, COMMENT_EXCLUDE)
    if grown:
        report_comment_growth(grown, measured.blocks)
        status = 1

    if status and mode == 'update':
        print('--update never raises an entry or adds a file; that edit is made by hand.')
    return status


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog='source-size-ratchet.py',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(
            f'Fail when a tracked source file over {THRESHOLD:,} lines is missing from {BASELINE}\n'
            f'or more than {HEADROOM_PERCENT}% longer than its entry there. Files already over the threshold\n'
            'may stay as long as they are; taking one past its headroom is a hand edit to its\n'
            'baseline entry, explained in the pull request. Generated trees are excluded by glob\n'
            f'in {EXCLUDE}.\n'
            '\n'
            f'Comment blocks over {BLOCK_THRESHOLD} lines are ratcheted the same way, as a total and a\n'
            f'longest per file, in {COMMENT_BASELINE} with exclusions in {COMMENT_EXCLUDE};\n'
            'until that baseline exists they are noted rather than enforced.'),
        epilog=('Exit status: 0 clean, 1 a file grew past a baseline, 2 the tool itself failed.\n'
                '--report exits 0 whenever it produced its listing, oversize blocks or none.'))
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        '--update', dest='mode', action='store_const', const='update',
        help='rewrite each existing baseline downwards only: lower numbers that shrank and drop files at '
             'or under the threshold, gone or excluded; never raise or add one (exits 1 if anything grew)')
    # argparse checks a bare --init's const against choices, so const has
    # to be one of them.
    modes.add_argument(
        '--init', nargs='?', const='both', choices=('both', 'comments', 'length'), default=None,
        help='write the named baseline, or both, from scratch from the current tree, when adopting the '
             'tool or its comment half; the other baseline is left as it is')
    modes.add_argument(
        '--report', dest='mode', action='store_const', const='report',
        help='list every comment block over the threshold as "<path>:<line> <length>", longest first, '
             'reading no baseline')
    args = parser.parse_args(argv)
    mode = 'init' if args.init is not None else args.mode or 'check'

    try:
        top = os.fsdecode(git('rev-parse', '--show-toplevel')).rstrip('\n')
        os.chdir(top)
        return run(mode, args.init)
    except (ToolError, OSError) as e:
        print(f'source-size-ratchet: error: {e}', file=sys.stderr)
        return 2
    except (UnicodeError, ValueError) as e:
        # A backstop: an unexpected name or byte is still the tool
        # failing, not a file growing, so it must not exit 1.
        print(f'source-size-ratchet: error: {e!r}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
