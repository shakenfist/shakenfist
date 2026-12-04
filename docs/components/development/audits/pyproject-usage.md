# Audit: pyproject.toml usage

## What we check

All Python projects must use `pyproject.toml` for packaging and
dependency management:

* Any repository containing tracked Python files must have a
  `pyproject.toml` at the repository root.
* Legacy packaging files (`setup.py`, `setup.cfg`) must not exist
  alongside it.

Repositories where Python is incidental are excluded: Rust projects
(any Python present is helper scripts), docs-only repositories, the
`actions` library of composite actions and reusable workflows, this
repository (its Python is the audit scripts, which run from a
checkout and are never packaged), and `kerbside-patches` (a patch
archive with Python helper scripts, not a Python project). Rust
projects need no declaration -- the check reads a `Cargo.toml` at the
root of the clone and exempts the repository on that alone. The rest
are declared `not_python` or `is_docs_only` in `REPO_OVERRIDES` in
`scripts/audit/repo.py`.

A file that is a byte-for-byte copy of a Python file under this
repository's `templates/` is not counted, wherever it sits. The source
size ratchet's `tools/source-size-ratchet.py` is the case this exists
for: every repository adopting that template carries it, whatever the
repository is written in, so a TypeScript or Go repository that adopted
it would otherwise be told to add a `pyproject.toml` for the fleet's
own tooling. Only an exact copy is set aside. A copy that has drifted
is counted as the repository's own Python, and the template's own
criterion reports the drift; Python of the repository's own beside an
exact copy still fails. The templates are found by walking
`templates/` rather than from a list, so a second Python template is
recognised the moment it lands.

Note that `requirements.txt` / `test-requirements.txt` removal is
covered by the [release process audit](/components/development/audits/release-process/), and the
generated version file rules are covered by the
[generated version file audit](/components/development/audits/version-file-gitignore/).

## Template

No template -- use the `pyproject.toml` in `kerbside`, `occystrap`,
and `shakenfist` as examples of our implementation style.

## Projects

Per-project compliance for this criterion is regenerated
on every run of the consistency audit: see
[the compliance page](/components/development/audits/compliance/#pyproject-usage).
