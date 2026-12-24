# Audit: Test and tooling separation

## What we check

In a repository that ships a Python package, tests of the repository's
own machinery live in a `tools/` directory somewhere beneath the
package's `tests/`, and the product tests do not depend on them:

* a test module outside `tools/` must not exercise the repository's
  own tooling. One is reported when its code holds a path into
  `tools/`, `.github/` or a functional suite (`deploy/<name>_ci/`)
  **and** it imports nothing from the package's own code;
* a test module outside `tools/` must not import from inside it. A
  helper that both kinds of test need sits above the two.

`shakenfist/tests/tools/` and `kerbside/tests/unit/tools/` are the
worked examples. Where the product tests live is the repository's
choice: kerbside gives them a directory of their own, and shakenfist
leaves them where they were.

A repository with no `pyproject.toml`, one that is documentation only,
one where Python is incidental, and one with no test module inside a
Python package are N/A. A module is inside a package when a tracked
`__init__.py` sits above its `tests/` directory, so a repository using
namespace packages without one is N/A too. That covers `actions` and `development`, whose
product is tooling, so there are no two kinds of test to separate.

## Why

A failing test, or a file a reader has just opened, should say whether
it is about production code. In December 2026 about half of kerbside's
unit test modules, and 76 of shakenfist's, tested CI scripts, workflows
and documentation from the same flat directory as the tests of the
proxy and the hypervisor, and only reading each one told them apart.

There is no minimum size. A repository with one tooling test moves one
file now, where kerbside and shakenfist moved 106 between them.

## What decides which kind a test is

What it guards: does an operator or user run it, or does only the
repository? Shipped templates, example configuration and deployment
roles are product, and so is a test holding product code and its
documentation together. Checks of documentation or repository
structure alone are tooling.

A script sees only part of that. Scored against the two repositories
as sorted by hand, the rule above found 27 of kerbside's 30 tooling
modules and 57 of shakenfist's 76, and wrongly reported one module in
the two together. Dropping the import half finds seven more in
shakenfist and wrongly reports eight, and every wrong report is an
issue filed on somebody's repository. So the audit takes the clear
cases, and the `test-tooling-separation` shared block, which the
[push-audit](/components/development/audits/push-audit/) audit requires, asks the reviewer about
the rest.

A module the audit cannot read or parse is named in the details rather
than failed.

## Exceptions

A product test may legitimately name tooling and import no product
code, such as one comparing a shipped data file with the lanes that
test it. Mark it with a comment anywhere in the module:

```python
# audit-ok: test-tooling-separation -- compares shipped data with CI
```

The reason is required, and the marker without one is a finding. The
marker does not excuse an import from the tooling tests.

## Template

No template. The reviewer wording is
`templates/shared-blocks/test-tooling-separation.md`.

## Projects

Per-project compliance for this criterion is regenerated
on every run of the consistency audit: see
[the compliance page](/components/development/audits/compliance/#test-tooling-separation).
