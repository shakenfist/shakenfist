# Audit: Source size ratchet

## What we check

Every repository with tracked source files carries the source size
ratchet from
[templates/source-size-ratchet/](https://github.com/shakenfist/development/tree/main/templates/source-size-ratchet),
wired so that it gates a merge:

| What | Where |
|------|-------|
| The script | `tools/source-size-ratchet.py`, byte-identical to `source-size-ratchet.py` in the template |
| The comment baseline | `tools/comment-block-baseline`, a regular file, even if it holds only the header `--init comments` writes |
| The hook | A `.pre-commit-config.yaml` hook whose `entry:` runs `tools/source-size-ratchet.py` |
| The CI lane | At least one workflow that runs every hook, as `pre-commit run --all-files` does, that runs the hook by the `id:` the repository's own config gives it, or that invokes `tools/source-size-ratchet.py` itself |

The comment baseline is required because the script reads its absence
as the comment pass not being adopted: it counts the oversize comment
blocks, prints a note and passes. A repository with every other row in
place, and no comment baseline, therefore enforces the length ratchet
and nothing about comments -- the state fifteen of the fleet's
repositories were found in when this row was added. A link or a
special file at the name is reported separately, as not a regular
file: the script refuses to read one, so its hook fails on every
commit until whatever occupies the name is removed.

The hook and the lane are required together, and each is judged on its
own. A repository with a lane and no hook is told only that the hook is
missing, and one with a hook and no lane only that CI does not reach
it; the finding about the lane appears only when no workflow runs every
hook, none invokes the script, and none runs the ratchet's hook by id.

The copy is compared as bytes, not as text, so a copy that differs
only in its line endings fails. A copy that is missing fails, and so
does one the audit will not read: a link, dangling or out of the
checkout, a directory, or a file over the read cap.

The hook is matched by its `entry:` value rather than by its id, so a
repository that renamed the hook still passes, and a comment naming the
tool does not. Neither does the path in a `files:` or `exclude:`
pattern, or in a sibling key of a hook whose `entry:` runs something
else: that names the script without running it. The entry may be a
plain, quoted or block scalar, and may be the first key of its hook's
list item.

The CI lane is any one of three shapes:

* a workflow running every hook, as `pre-commit run --all-files` does;
* a workflow invoking the script, which is `python` or `python3`, with
  or without `-I`, or `./`, in front of the path;
* a workflow running the hook by name, `pre-commit run <id>`, where
  `<id>` is the `id:` that this repository's own config gives the hook
  whose `entry:` runs the script. The id is the repository's to choose,
  so it is read from the config rather than fixed.

The path in an `on.<event>.paths` filter, a paths-filter list or a `git
diff --name-only` grep triggers or selects something and runs nothing,
so it is not a lane. Nor is `pre-commit run <some other hook>`, which
runs that hook and no others.

A repository whose index holds no file with a source extension the
script counts is reported as not applicable. Which extensions those
are -- C, C++, Go, Rust, Python, shell, CSS and the JavaScript and
TypeScript family -- is `SOURCE_EXTENSIONS` in the template's own
`source-size-ratchet.py`, and the criterion reads the list out of
that file rather than keeping one of its own, so the two cannot
disagree about what counts. Read it there rather than from a copy on
this page: a list restated in prose is how the note about which
criteria reach the network once fell two checks behind what the audit
did.

## Why the CI lane is part of it

A hook in `.pre-commit-config.yaml` gates a commit made by somebody
who has pre-commit installed. It gates a merge only if something in CI
runs it, and until it does, a branch pushed with `--no-verify` carries
whatever it likes. The shapes the fleet uses are accepted: a single
lane running `pre-commit run --all-files`, which runs every declared
hook, and a job per hook, which reaches this one by invoking the script
directly or by running the hook under its own id.

An invocation that names a single *other* hook -- `pre-commit run
<some other hook>` -- is not a lane for this criterion. It runs that
hook and no others, so a repository whose ratchet job had been deleted
would otherwise pass on the strength of a job that lints something
else.

## Why a ratchet at all

A file that is already too long rarely got there in one pull request.
It grows a few dozen lines at a time, each landing reviewed on its own
merits, and none of them is the one that made it large. A review
scoped to a diff cannot see growth that only shows up across fifty
diffs.

So every file longer than 1,500 lines -- the length at which
`templates/shared-blocks/source-file-size.md` says a file wants a
stated reason to stay whole -- is listed in `tools/source-size-baseline`
with a length at or under its own -- a floor, not a measurement -- and the baseline is exactly the list of files
that owe such a reason. A listed file may stay that long for ever. It
may not grow past its entry plus 5% headroom, and no new file may
cross the line, unless the pull request that does it also edits the
baseline: a one-line diff a reviewer cannot scroll past.

## What this does not check

The ratchet is not re-run here. Whether the baseline is honoured is
the hook's job on every pull request, and an audit that re-judged it
would only disagree with CI.

`tools/source-size-baseline` is not required to exist. The script
reads a missing length baseline as an empty one and fails any file over
the threshold, so a repository with nothing that long is compliant
without the file. Neither exclude file is required: each is for a
repository that has a generated or vendored tree to leave out.

The hook's `verbose:` setting is not read either: the criterion
compares the script's bytes and finds the hook by its `entry:`. An
adopter can pass the audit with the 5% band and none of the notes that
make it visible, so the notes are advisory for adopters.

Nor is the comment baseline compared with the tree. A repository can
commit only the header while its tree holds oversize blocks; the
script then fails every pull request until the baseline lists them, so
that state does not survive the first push.

A fork-guarded CI job satisfies the lane requirement while reporting
no verdict on a pull request from a fork. That is the trade the
template's job snippet makes deliberately -- the alternative is
running a pull request's own code on this fleet's self-hosted runners
-- and this criterion cannot see the guard without parsing conditions
it has no business parsing. A repository that takes contributions from
forks should know that the ratchet is enforced on the merge rather
than on the fork's pull request.

The lane pattern accepts an invocation without `-I`, so a repository
can satisfy this criterion while running the check with `tools/` first
on its import path -- the condition the template README's first
adoption step exists to prevent, under which a planted
`tools/fnmatch.py` would run in place of the standard library's inside
the check itself. A lane that executes the file directly is isolated
whichever spelling it uses, because the script's own shebang carries
the flag; what is unguarded is a lane that names an interpreter and
omits it.

Demanding `-I` would be wrong rather than stricter, which is why the
pattern is not tightened. One accepted lane is `pre-commit run <id>`,
where the flag lives in the hook's `entry:` and never appears in the
workflow line at all, so a pattern requiring it would fail a
repository whose lane is correct. Nor is that `entry:` checked for the
flag: a hook counts as running the ratchet when its `entry:` merely
contains the script's path, so an entry that has dropped `-I`
satisfies this criterion with every lane shape -- including
`pre-commit run --all-files` and `pre-commit run <id>`. The isolation
is a property of the stanza an adopter copies, not something this
criterion measures. The residual is stated here instead, as the fork
guard's is above.

## How to fix it

Follow "Adopting it" in the template's README: copy the script
unmodified and check it with `git hash-object` against the template,
merge the hook stanza into `.pre-commit-config.yaml`, write both
baselines with `python3 -I tools/source-size-ratchet.py --init`, and -- if CI
runs hooks individually rather than with `pre-commit run --all-files`
-- paste the template's CI job snippet into the workflow that gates
merges.

Make changes in the template, not in a repository's copy, and re-sync
the copies: the script's threshold is a constant rather than a flag so
that one review of the template is a review of every copy, and a copy
differing by a byte is a blob that has to be reviewed again everywhere
it is carried.

A repository that already has the length baseline and is missing only
the comment one runs `python3 -I tools/source-size-ratchet.py --report`
first, to look for generated or vendored paths that belong in
`tools/comment-block-exclude`, then `--init comments`, which writes the
comment baseline and leaves the length baseline alone.

## Template

[templates/source-size-ratchet/](https://github.com/shakenfist/development/tree/main/templates/source-size-ratchet).
Its README describes what the script counts, what it does not, and
what the adopting repository writes for itself.

The reasoning behind the ratchet, the measurements that motivated it
and the pilot that settled how it is enforced are in
[PLAN-size-ratchet.md](/components/development/plans/PLAN-size-ratchet/).

## Projects

Per-project compliance for this criterion is regenerated
on every run of the consistency audit: see
[the compliance page](/components/development/audits/compliance/#source-size-ratchet).
