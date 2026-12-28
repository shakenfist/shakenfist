# Copyright 2026 Michael Still and contributors

"""Tests that a test of our own machinery is filed with the others.

`standards.md` says tests of the tooling live in
`shakenfist/tests/tools/`, and the `test-tooling-separation` consistency
audit measures the part of that a parse can see: a module outside this
directory whose *code* names a path into `tools/`, `.github/` or
`shakenfist/deploy/shakenfist_ci/`, and which imports nothing of the
product, is a tooling test filed with the product tests. A module
outside this directory importing from inside it is reported whatever
else it is, because it makes the product suite depend on the tooling
one.

That audit runs daily against the published repository and files an
issue up to a day later, by which time the module has merged and the
flat directory has one more test of a workflow in it. Issue #5466 was
filed that way, naming two modules. This is the local half, so the
change which misfiles a test fails in the pull request which makes it.

The classification is deliberately the audit's and not a better one of
our own: a local rule which disagreed would either pass a change the
audit then files an issue about, or fail one the audit is happy with.
What the rule cannot judge -- chiefly a tooling test which also imports
product code -- is left to the reviewer, as the audit leaves it.

A product test which legitimately reads the tooling, such as one
holding shipped data against the lanes which test it, carries
`# audit-ok: test-tooling-separation -- <reason>` in a comment. The
reason is part of the marker: an unexplained exemption cannot be told
from a silenced finding. The marker is read from comments only, so a
string quoting one exempts nothing.
"""

import ast
import io
import os
import re
import tokenize

from shakenfist.tests import base
from shakenfist.tests.tools import tracked_files


REPO_ROOT = os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

#: The package whose tests these are, and the directory beneath its
#: tests which holds the tests of our own machinery.
PRODUCT_PACKAGE = 'shakenfist'
TOOLING_PACKAGE = 'shakenfist.tests.tools'

#: Repository-root directories only a tooling test reaches into. Matched
#: as the first component of a path, because either is an ordinary word
#: further along one.
TOOLING_ROOTS = ('tools', '.github')

#: The functional suite, which CI runs against a deployment and is not
#: itself what is deployed. Distinctive enough to match anywhere.
CI_SUITE = 'shakenfist_ci'

MARKER_RE = re.compile(
    r'#[ \t]*audit-ok:[ \t]*test-tooling-separation\b'
    r'(?:[ \t]*--[ \t]*(\S.*))?')

#: A floor on what the listing found, so a guard which silently stopped
#: finding its subject fails rather than passes. The unit and functional
#: suites had 489 modules between them when this was written, and the
#: audit reads both.
MINIMUM_MODULES = 400


def test_modules(root):
    """Every tracked unit test module, as paths relative to root."""
    found = []
    for relative in tracked_files.tracked_files(root):
        parts = relative.split(os.sep)
        if parts[0] != PRODUCT_PACKAGE or 'tests' not in parts[:-1]:
            continue
        if re.fullmatch(r'test_\w+\.py', parts[-1]):
            found.append(relative)
    return found


def imported_names(tree):
    """Every dotted name an import in the tree binds, made absolute.

    `from a import b` yields `a.b`, which is right whether `b` is a
    module or something `a` defines, because only a prefix is compared.
    Relative imports are not resolved: nothing in the suite uses one,
    and a name which cannot be read as absolute must not be read as a
    product import.
    """
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom) and not node.level:
            base_name = node.module or ''
            for alias in node.names:
                yield f'{base_name}.{alias.name}'


def code_strings(tree):
    """Every string constant in the tree which is not a docstring.

    Prose naming a tool is how a product test explains itself; a string
    the code uses is how a test reaches for the tool.
    """
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                             ast.AsyncFunctionDef)):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr):
                docstrings.add(id(first.value))

    for node in ast.walk(tree):
        if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                and id(node) not in docstrings):
            yield node.value


def names_tooling(tree):
    """Does the code hold a path into the repository's own tooling?"""
    for value in code_strings(tree):
        parts = value.removeprefix('./').split('/')
        if parts[0] in TOOLING_ROOTS or CI_SUITE in parts:
            return True
    return False


def imports_product(names):
    """Does an import name the product, rather than the test suite?"""
    return any(name.split('.')[0] == PRODUCT_PACKAGE
               and 'tests' not in name.split('.')
               for name in names)


def imports_tooling(names):
    return any(name == TOOLING_PACKAGE
               or name.startswith(f'{TOOLING_PACKAGE}.') for name in names)


def markers(content):
    """Each audit-ok marker in a comment, as its reason or None."""
    found = []
    try:
        tokens = tokenize.generate_tokens(io.StringIO(content).readline)
        comments = [token.string for token in tokens
                    if token.type == tokenize.COMMENT]
    except (tokenize.TokenError, IndentationError, SyntaxError):
        # A module which does not tokenise is a failure of the parse
        # below, which says so with the exception.
        comments = []

    for comment in comments:
        match = MARKER_RE.search(comment)
        if match:
            found.append(match.group(1))
    return found


def classify(content):
    """How the audit reads one module: (misplaced, dependent, reasons).

    `misplaced` is for a module outside the tooling directory, so the
    caller applies it only to those; `dependent` holds whatever that
    module's location is.
    """
    tree = ast.parse(content)
    names = list(imported_names(tree))
    reasons = markers(content)
    return (not reasons and names_tooling(tree) and not imports_product(names),
            imports_tooling(names),
            reasons)


class ToolingTestSeparationTestCase(base.ShakenFistTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        # One parse of the suite, shared: the modules are read from disk
        # and nothing below mutates them.
        cls.modules = test_modules(REPO_ROOT)
        cls.verdicts = {}
        for relative in cls.modules:
            with open(os.path.join(REPO_ROOT, relative)) as f:
                cls.verdicts[relative] = classify(f.read())

    def _tooling(self, relative):
        parts = relative.split(os.sep)
        return 'tools' in parts[parts.index('tests') + 1:-1]

    def test_the_listing_found_the_suite(self):
        self.assertGreaterEqual(
            len(self.modules), MINIMUM_MODULES,
            f'Only {len(self.modules)} unit test modules were found, so this '
            'guard is no longer reading the suite it checks')

    def test_no_tooling_test_sits_among_the_product_tests(self):
        misplaced = [relative for relative, verdict in self.verdicts.items()
                     if verdict[0] and not self._tooling(relative)]
        self.assertEqual(
            [], sorted(misplaced),
            'These test modules name a path into tools/, .github/ or the '
            'functional suite and import nothing of the product, so they '
            'test our own machinery and belong in shakenfist/tests/tools/. '
            'If one is really a product test, say why in an '
            '"# audit-ok: test-tooling-separation -- <reason>" comment.')

    def test_no_product_test_imports_the_tooling_tests(self):
        dependent = [relative for relative, verdict in self.verdicts.items()
                     if verdict[1] and not self._tooling(relative)]
        self.assertEqual(
            [], sorted(dependent),
            f'These test modules import from {TOOLING_PACKAGE}, which makes '
            'the product suite depend on the tooling one. A helper both '
            'kinds of test need sits above the two, as '
            'shakenfist/tests/base.py does.')

    def test_every_exemption_gives_a_reason(self):
        unexplained = [relative for relative, verdict in self.verdicts.items()
                       if any(reason is None for reason in verdict[2])
                       and not self._tooling(relative)]
        self.assertEqual(
            [], sorted(unexplained),
            'These test modules carry the audit-ok marker with no reason '
            'after it. Write "-- <why this is a product test>", because an '
            'unexplained exemption cannot be told from a silenced finding.')


class ClassificationTestCase(base.ShakenFistTestCase):
    """The rule itself, on source written to exercise one arm each.

    The guard above passes while the rule is wrong in the permissive
    direction, so each arm is shown to fire.
    """

    def test_a_workflow_test_with_no_product_import_is_misplaced(self):
        misplaced, _, _ = classify(
            'import yaml\n'
            'from shakenfist.tests import base\n'
            'PATH = ".github/workflows/functional-tests.yml"\n')
        self.assertTrue(misplaced)

    def test_the_functional_suite_counts_wherever_it_appears(self):
        misplaced, _, _ = classify(
            'PATH = "shakenfist/deploy/shakenfist_ci/tests/test_api.py"\n')
        self.assertTrue(misplaced)

    def test_a_product_import_settles_it(self):
        misplaced, _, _ = classify(
            'from shakenfist import instance\n'
            'PATH = "tools/measure-change-size.sh"\n')
        self.assertFalse(misplaced)

    def test_prose_about_a_tool_is_not_a_path_into_one(self):
        misplaced, _, _ = classify(
            '"""Reads tools/measure-change-size.sh, or it would."""\n'
            'VALUE = "toolsmith"\n')
        self.assertFalse(misplaced)

    def test_an_ordinary_word_deeper_in_a_path_is_not_tooling(self):
        misplaced, _, _ = classify('PATH = "shakenfist/ansible/tools/x.py"\n')
        self.assertFalse(misplaced)

    def test_a_marker_with_a_reason_exempts_the_module(self):
        misplaced, _, reasons = classify(
            '# audit-ok: test-tooling-separation -- ships with the data\n'
            'PATH = ".github/workflows/functional-lanes.yml"\n')
        self.assertFalse(misplaced)
        self.assertEqual(['ships with the data'], reasons)

    def test_a_marker_without_a_reason_is_reported(self):
        misplaced, _, reasons = classify(
            '# audit-ok: test-tooling-separation\n'
            'PATH = ".github/workflows/functional-lanes.yml"\n')
        self.assertFalse(misplaced)
        self.assertEqual([None], reasons)

    def test_a_marker_inside_a_string_exempts_nothing(self):
        misplaced, _, reasons = classify(
            'TEXT = "# audit-ok: test-tooling-separation -- quoted"\n'
            'PATH = ".github/workflows/functional-lanes.yml"\n')
        self.assertTrue(misplaced)
        self.assertEqual([], reasons)

    def test_an_import_of_the_tooling_tests_is_a_dependency(self):
        _, dependent, _ = classify(
            'from shakenfist.tests.tools import tracked_files\n')
        self.assertTrue(dependent)

    def test_an_import_of_the_shared_base_is_not(self):
        _, dependent, _ = classify('from shakenfist.tests import base\n')
        self.assertFalse(dependent)
