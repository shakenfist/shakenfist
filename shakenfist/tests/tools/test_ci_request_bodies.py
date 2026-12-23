# Copyright 2026 Michael Still and contributors
"""Every request body the functional suite sends names declared parameters.

Request validation is check-only but it is not forgiving: an undeclared
body key is refused with ``<name>: not declared by this endpoint`` and a
400, before the handler runs. That is deliberate -- it is the contract
``cluster_ci_tests/test_api_validation.py`` asserts -- and it means a
functional test which sends one key the endpoint does not declare never
reaches its own assertions, however correct they are.

Which is exactly what happened to the OIDC login suite (issue 5152). One
helper built one issuer body and sent it to two endpoints: ``POST
/auth/issuers``, which takes the issuer's name in the body, and ``PUT
/auth/issuers/<issuer_name>``, which takes it in the path and therefore
does not declare it. Every repoint was refused, so the test which proves
that a human login is verified against ``client_id`` rather than against
the cluster's API URL failed in its own setup and asserted nothing. That
lane is weekly rather than merge-gating -- see
``test_ci_oidc_login_guard.py`` for why a provider does not run on the
merge-gating topology -- so the mistake was invisible for as long as it
took the lane to reach the provider step.

Nothing compared the suite's request bodies against the declarations
until this file did. ``external_api/declarations.py`` already knows what
every endpoint declares, and ``app.py``'s mounts say which endpoint a
URL reaches, so the comparison is derivable rather than a list of known
call sites: a sixteenth body is checked the day it is written.

What it reads, and what it therefore cannot:

* The suite is parsed with ``ast``, never imported -- it imports
  ``shakenfist_client``, which is not a test dependency here, the same
  reason ``test_ci_raw_creates.py`` gives.
* A request is recognised in two shapes: ``<client>._request_url(METHOD,
  url, data=body)``, where ``data`` is the JSON body, and
  ``requests.<method>(url, json=body)``. ``requests``' own ``data=`` is
  form encoded, which this API does not accept, so a dict there would be
  a different bug and is not read here.
* A URL is reduced to its literal text with everything it cannot read --
  a name, an attribute, a format conversion -- standing in as a
  wildcard, and then matched against the mounted routes segment by
  segment. One matching route is a result; none and several are both
  "not an API call this can place", which is how the provider's own
  endpoints and Loki's are skipped without naming them.
* A body is read as a dict literal, through one level of ``**``, and
  through a helper which does nothing but return one -- which is the
  shape the defect above was written in, and the only shape worth
  resolving: a body assembled by mutation is not readable here and is
  not checked.
* A key the endpoint declares in any location counts as declared,
  because that is what the validator does: ``CompiledEndpoint.names`` is
  location-agnostic, so a query parameter sent in the body is accepted.

A test which sends an undeclared key on purpose -- the refusal is a
published contract and is asserted functionally -- says so with an
``# undeclared-body: <reason>`` comment immediately above the call, the
same shape and the same empty-reason rule as ``# raw-create:``.
"""

import ast
import os
import re

from shakenfist.external_api import declarations
from shakenfist.tests import base


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
CI_SUITE = os.path.join(REPO_ROOT, 'shakenfist', 'deploy', 'shakenfist_ci')

# The mounts are read from wherever ``declarations`` reads the handlers,
# so a route and the declarations it is matched against cannot come from
# two copies of the tree. That the copy is this checkout rather than the
# installed wheel is pinned by test_parameter_declarations.py.
APP = declarations.APP

# The suite held 85 Python files when this was written, six of them
# sending a body this can read, and 63 keys were compared against a
# declaration. Both floors sit a long way below what they measure:
# their job is to catch a walk which found nothing, or a reducer which
# stopped being able to read anything, rather than to track either
# count.
MINIMUM_SUITE_FILES = 20
MINIMUM_CHECKED_KEYS = 30

# The body a handler reads as bytes rather than as named JSON keys,
# declared as ('body', 'body', 'binary', ...) -- base.RAW_BODY_PARAMETER
# and the only argtype which marks it. Duplicated rather than imported
# because importing base.py means importing flask and flasgger, which
# this audit does not otherwise need.
RAW_BODY_PARAMETER = 'body'
RAW_BODY_ARGTYPE = 'binary'

# The HTTP methods a route can carry, lowercased as declarations and the
# validation registry key them.
HTTP_METHODS = ('get', 'post', 'put', 'delete', 'patch')

# How a request is spelled in the suite. The private _request_url() is
# used deliberately in several places -- no public client method sends a
# key the API does not declare, which is the point of some of those
# tests -- so it is the shape most worth reading.
CLIENT_REQUEST = '_request_url'
REQUESTS_MODULE = 'requests'

# Stands in for every part of a URL this cannot read. A NUL cannot
# appear in source, so it cannot collide with literal text.
WILDCARD = '\x00'

MARKER_RE = re.compile(r'^\s*#\s*undeclared-body:\s*(.*)$')
COMMENT_RE = re.compile(r'^\s*#')

# A printf conversion in a format string, including its flags, width,
# precision and length modifier. The type letter is captured so that
# '%%' stays a literal percent rather than becoming a wildcard.
CONVERSION_RE = re.compile(
    r'%(?:\([^)]*\))?[-+ #0]*[0-9*]*(?:\.[0-9*]+)?[hlL]?(?P<type>.)')

# How far a helper may be followed. A helper which returns another
# helper's result is read; a cycle, or a chain longer than this, answers
# "unreadable" rather than recursing.
MAX_DEPTH = 4


def mounted_routes(app=APP):
    """Route rule to endpoint class name, from app.py's mounts.

    Read from source for the same reason everything else here is: a
    bare interpreter can run this, and an endpoint which would abort
    sf-api at import time can still be audited.

    A class mounted on several routes appears once per route, which is
    what a URL match needs -- the collection and the item are different
    requests even though ``declarations`` keys both on the one class.
    """
    out = {}
    with open(app, encoding='utf-8') as f:
        tree = ast.parse(f.read())
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if getattr(node.func, 'attr', '') != 'add_resource':
            continue
        if not node.args or not isinstance(
                node.args[0], (ast.Name, ast.Attribute)):
            continue
        cls = ast.unparse(node.args[0]).split('.')[-1]
        for arg in node.args[1:]:
            route = declarations.literal(arg)
            if isinstance(route, str):
                out[route] = cls
    return out


def declared_names():
    """Every parameter name each handler declares, by (class, method).

    The value is None for a handler which reads the raw request body:
    there are no named keys to check, and a declaration list this
    cannot read statically is already a failure in
    ``test_parameter_declarations.py`` rather than something to
    re-report here.
    """
    out = {}
    raw = set()
    for path, _, cls, fn in declarations.handlers():
        key = (cls.name, fn.name)
        names = out.setdefault(key, set())
        for declaration in declarations.declarations(fn, path, cls.name):
            if (declaration.name == RAW_BODY_PARAMETER
                    and declaration.argtype == RAW_BODY_ARGTYPE):
                raw.add(key)
            if declaration.name:
                names.add(declaration.name)
    for key in raw:
        out[key] = None
    return out


def _single_return(fn):
    """The expression a helper does nothing but return, or None.

    A docstring is allowed ahead of the return and nothing else is: a
    helper which builds its answer in steps cannot be read from its
    source here, and guessing at one is how an audit starts reporting
    on bodies that are not sent.
    """
    body = list(fn.body)
    if (body and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)):
        body = body[1:]
    if len(body) != 1 or not isinstance(body[0], ast.Return):
        return None
    return body[0].value


def _helpers(tree):
    """Single-return helpers by name, for the whole module.

    A name defined more than once is dropped rather than guessed at,
    whether or not the definitions agree: resolving one of two
    same-named helpers is a confidently wrong answer, and this audit's
    "cannot read it" arm is harmless.
    """
    found = {}
    duplicated = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if node.name in found:
            duplicated.add(node.name)
            continue
        returned = _single_return(node)
        if returned is not None:
            found[node.name] = returned
    for name in duplicated:
        found.pop(name, None)
    return found


def _resolve_call(node, helpers, depth):
    """The expression a call to a readable helper returns, or None."""
    if depth >= MAX_DEPTH or not isinstance(node, ast.Call):
        return None
    name = getattr(node.func, 'attr', None) or getattr(node.func, 'id', None)
    return helpers.get(name)


def _format_wildcards(text):
    """A format string with each of its conversions made a wildcard."""
    out = []
    position = 0
    for match in CONVERSION_RE.finditer(text):
        out.append(text[position:match.start()])
        out.append('%' if match.group('type') == '%' else WILDCARD)
        position = match.end()
    out.append(text[position:])
    return ''.join(out)


def reduce_url(node, helpers=None, depth=0):
    """A URL expression as literal text, with wildcards for the rest.

    Every form the suite uses is here: a literal, concatenation,
    percent formatting, an f-string, and a call to a helper which
    returns one of those. Anything else -- a name, an attribute, a
    method call -- is a wildcard, which is what makes a URL built
    somewhere this cannot see unplaceable rather than mismatched.
    """
    helpers = {} if helpers is None else helpers
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else WILDCARD

    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return (reduce_url(node.left, helpers, depth)
                + reduce_url(node.right, helpers, depth))

    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        return _format_wildcards(reduce_url(node.left, helpers, depth))

    if isinstance(node, ast.JoinedStr):
        return ''.join(
            value.value if (isinstance(value, ast.Constant)
                            and isinstance(value.value, str)) else WILDCARD
            for value in node.values)

    if isinstance(node, ast.Call):
        returned = _resolve_call(node, helpers, depth)
        if returned is not None:
            return reduce_url(returned, helpers, depth + 1)

    return WILDCARD


def _segment_matches(segment, route_segment):
    """Could one URL segment be this segment of a mounted route?"""
    if WILDCARD in segment:
        return True
    if route_segment.startswith('<') and route_segment.endswith('>'):
        return True
    return segment == route_segment


def match_route(url, routes):
    """The one route a reduced URL can be, as (rule, class), or None.

    Matched on segments so that a wildcard cannot swallow a slash it
    would not have swallowed at runtime -- except for the one standing
    in for the client's base URL, which has no path and so occupies the
    empty segment ahead of the first slash.

    Several matching routes is the same answer as none. A URL reduced
    to little more than wildcards could be any route of its length, and
    checking it against whichever one sorted first would report on an
    endpoint the suite never called.
    """
    segments = url.split('?')[0].split('/')
    matched = [(rule, cls) for rule, cls in sorted(routes.items())
               if len(rule.split('/')) == len(segments)
               and all(_segment_matches(segment, route_segment)
                       for segment, route_segment
                       in zip(segments, rule.split('/')))]
    if len(matched) == 1:
        return matched[0]
    return None


def body_keys(node, helpers=None, depth=0):
    """The body keys an expression sends, or None if it is unreadable.

    Returns the keys which could be read. A dict whose keys are not all
    literal strings, or which spreads something unreadable, still yields
    the keys which are literal: those are checkable and the rest are
    not, and reporting on what can be read is the whole of what this
    audit claims to do.
    """
    helpers = {} if helpers is None else helpers
    if isinstance(node, ast.Dict):
        keys = set()
        for key, value in zip(node.keys, node.values):
            if key is None:
                spread = body_keys(value, helpers, depth + 1)
                if spread:
                    keys |= spread
                continue
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                keys.add(key.value)
        return keys

    if isinstance(node, ast.Call) and depth < MAX_DEPTH:
        returned = _resolve_call(node, helpers, depth)
        if returned is not None:
            return body_keys(returned, helpers, depth + 1)

    return None


def _keyword(node, name):
    for keyword in node.keywords:
        if keyword.arg == name:
            return keyword.value
    return None


def request_sites(tree):
    """Every request this can read, as (lineno, method, url, body) nodes.

    The body node is None for a request which sends none, which is most
    of them; those are kept so that a caller can say how much of the
    suite it looked at.
    """
    sites = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute):
            continue

        if func.attr == CLIENT_REQUEST:
            if len(node.args) < 2:
                continue
            method = declarations.literal(node.args[0])
            if not isinstance(method, str):
                continue
            body = (node.args[2] if len(node.args) > 2
                    else _keyword(node, 'data'))
            sites.append((node.lineno, method.lower(), node.args[1], body))
            continue

        if (func.attr in HTTP_METHODS
                and isinstance(func.value, ast.Name)
                and func.value.id == REQUESTS_MODULE):
            url = node.args[0] if node.args else _keyword(node, 'url')
            if url is None:
                continue
            sites.append(
                (node.lineno, func.attr, url, _keyword(node, 'json')))

    return sites


def _preceding_comment_block(lines, lineno):
    """Contiguous comment lines immediately above 1-indexed `lineno`."""
    block = []
    i = lineno - 2
    while i >= 0 and COMMENT_RE.match(lines[i]):
        block.insert(0, lines[i])
        i -= 1
    return block


def marker_reason(lines, lineno):
    """The ``undeclared-body:`` reason above a call, or None.

    Any line of the comment block carries it, not only the first, and an
    empty reason is no marker at all -- both for the reasons
    ``test_ci_raw_creates.py`` gives: an ordinary comment above a marker
    should not silently disable it, and the exemption should not be
    buyable by pasting a bare marker line.
    """
    for line in _preceding_comment_block(lines, lineno):
        match = MARKER_RE.match(line)
        if match and match.group(1).strip():
            return match.group(1).strip()
    return None


def audit_source(source, routes, declarations_by_handler):
    """Undeclared body keys in one file, and how many keys were checked.

    Returns (findings, checked), where a finding is a
    (lineno, method, rule, key) tuple and `checked` counts the keys
    which were compared against a declaration -- so a caller can tell a
    file with nothing wrong from a file this could not read.
    """
    tree = ast.parse(source)
    lines = source.splitlines()
    helpers = _helpers(tree)

    findings = []
    checked = 0
    for lineno, method, url, body in request_sites(tree):
        if body is None:
            continue
        keys = body_keys(body, helpers)
        if not keys:
            continue
        placed = match_route(reduce_url(url, helpers), routes)
        if placed is None:
            continue
        rule, cls = placed
        names = declarations_by_handler.get((cls, method), set())
        if names is None:
            # The handler reads raw bytes, so it declares no keys and a
            # JSON body is not what it is being sent.
            continue
        if marker_reason(lines, lineno):
            continue
        checked += len(keys)
        for key in sorted(keys - names):
            findings.append((lineno, method, rule, key))
    return findings, checked


class RequestBodyDeclarationTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.routes = mounted_routes()
        self.declared = declared_names()

    # -- the machinery -------------------------------------------------

    def test_the_mounts_and_the_declarations_were_read(self):
        """Neither source is empty, or everything below is vacuous."""
        self.assertIn('/auth/issuers', self.routes)
        self.assertEqual(
            'AuthIssuerEndpoint', self.routes['/auth/issuers/<issuer_name>'])
        self.assertIn(
            'name', self.declared[('AuthIssuersEndpoint', 'post')])
        self.assertNotIn(
            'name', self.declared[('AuthIssuerEndpoint', 'put')])

    def test_the_check_recognises_an_undeclared_key(self):
        """The positive control: the defect this file exists for.

        One helper, two endpoints, and the name the create takes in its
        body is the name the update takes in its path.
        """
        source = (
            "class T:\n"
            "    def _issuer_body(self):\n"
            "        return {'name': self.name, 'audience': self.audience}\n"
            "    def create(self):\n"
            "        self.client._request_url(\n"
            "            'POST', '/auth/issuers', data=self._issuer_body())\n"
            "    def repoint(self):\n"
            "        self.client._request_url(\n"
            "            'PUT', '/auth/issuers/' + self.name,\n"
            "            data=self._issuer_body())\n")
        findings, checked = audit_source(source, self.routes, self.declared)
        self.assertEqual(
            [(8, 'put', '/auth/issuers/<issuer_name>', 'name')], findings)
        self.assertEqual(4, checked)

    def test_a_body_spread_into_another_is_resolved(self):
        """The shape the fix uses, which has to be readable to be checked."""
        source = (
            "class T:\n"
            "    def _issuer_body(self):\n"
            "        return {'audience': self.audience}\n"
            "    def _creation_body(self):\n"
            "        return {'name': self.name, **self._issuer_body()}\n"
            "    def create(self):\n"
            "        self.client._request_url(\n"
            "            'POST', '/auth/issuers',\n"
            "            data=self._creation_body())\n")
        findings, checked = audit_source(source, self.routes, self.declared)
        self.assertEqual([], findings)
        self.assertEqual(2, checked)

    def test_a_marked_call_is_exempt_and_a_bare_marker_is_not(self):
        """The refusal itself is a published contract and is tested."""
        call = (
            "self.client._request_url(\n"
            "    'GET', '/instances',\n"
            "    data={'all': False, 'no_such_parameter': 'zzz'})\n")
        findings, _ = audit_source(
            '# undeclared-body: the refusal is the property under test\n'
            + call, self.routes, self.declared)
        self.assertEqual([], findings)

        findings, _ = audit_source(
            '# undeclared-body:\n' + call, self.routes, self.declared)
        self.assertEqual(
            [(2, 'get', '/instances', 'no_such_parameter')], findings)

    def test_a_requests_call_is_read_and_form_data_is_not(self):
        """``json=`` is a JSON body; ``data=`` on requests is a form."""
        findings, checked = audit_source(
            "requests.post(self.base_url + '/auth/federated',\n"
            "              json={'token': t, 'rule': r, 'colour': 'red'})\n",
            self.routes, self.declared)
        self.assertEqual(
            [(1, 'post', '/auth/federated', 'colour')], findings)
        self.assertEqual(3, checked)

        findings, checked = audit_source(
            "requests.post(self.base_url + '/auth/federated',\n"
            "              data={'colour': 'red'})\n",
            self.routes, self.declared)
        self.assertEqual([], findings)
        self.assertEqual(0, checked)

    def test_a_url_this_cannot_place_is_not_reported(self):
        """The provider's own endpoints, and Loki's, arrive this way."""
        for url in ("token_endpoint",
                    "self._provider_url()",
                    "'%s/loki/api/v1/push' % LOKI_BASE_URL"):
            findings, checked = audit_source(
                'requests.post(%s, json={\'colour\': \'red\'})\n' % url,
                self.routes, self.declared)
            self.assertEqual([], findings, url)
            self.assertEqual(0, checked, url)

    def test_a_query_parameter_sent_in_the_body_is_declared(self):
        """What the validator does: names are location-agnostic.

        ``all`` is a query parameter on the instance listing, and the
        suite sends it in the body, which the API accepts.
        """
        findings, checked = audit_source(
            "self.client._request_url('GET', '/instances',\n"
            "                         data={'all': False})\n",
            self.routes, self.declared)
        self.assertEqual([], findings)
        self.assertEqual(1, checked)

    def test_the_url_forms_the_suite_uses_all_reduce(self):
        helpers = {'_rules_url':
                   ast.parse("'%s/auth/namespaces/%s/rules' % (a, b)"
                             ).body[0].value}
        for source, expected in (
                ("'/auth/issuers'", '/auth/issuers'),
                ("'/auth/issuers/' + self.issuer_name",
                 '/auth/issuers/' + WILDCARD),
                ("'/auth/issuers/%s/discover' % name",
                 '/auth/issuers/%s/discover' % WILDCARD),
                ("f'{self.base_url}/apispec_1.json'",
                 WILDCARD + '/apispec_1.json'),
                ("self._rules_url() + '/' + name",
                 '%s/auth/namespaces/%s/rules/%s' % (
                     WILDCARD, WILDCARD, WILDCARD)),
                ("url", WILDCARD),
                ("'100%% of %s' % name", '100% of ' + WILDCARD)):
            self.assertEqual(
                expected,
                reduce_url(ast.parse(source).body[0].value, helpers),
                source)

    def test_a_helper_defined_twice_is_not_resolved(self):
        """Two same-named helpers answer "unreadable", not "either"."""
        source = (
            "class A:\n"
            "    def _body(self):\n"
            "        return {'audience': 1}\n"
            "class B:\n"
            "    def _body(self):\n"
            "        return {'colour': 'red'}\n"
            "def create(self):\n"
            "    self.client._request_url(\n"
            "        'POST', '/auth/issuers', data=self._body())\n")
        findings, checked = audit_source(source, self.routes, self.declared)
        self.assertEqual([], findings)
        self.assertEqual(0, checked)

    def test_a_body_built_by_mutation_is_not_read(self):
        """Not every body is readable, and this one says so rather than
        guessing at half of it."""
        source = (
            "def create(self):\n"
            "    body = {'audience': 1}\n"
            "    body['colour'] = 'red'\n"
            "    self.client._request_url(\n"
            "        'POST', '/auth/issuers', data=body)\n")
        findings, checked = audit_source(source, self.routes, self.declared)
        self.assertEqual([], findings)
        self.assertEqual(0, checked)

    def test_an_unreadable_key_does_not_hide_its_siblings(self):
        """A computed key is skipped; the literal ones are still checked."""
        source = (
            "def create(self):\n"
            "    requests.post(self.base_url + '/auth/federated',\n"
            "                  json={CLAIM: 'x', 'colour': 'red'})\n")
        findings, checked = audit_source(source, self.routes, self.declared)
        self.assertEqual(
            [(2, 'post', '/auth/federated', 'colour')], findings)
        self.assertEqual(1, checked)

    # -- the guard -----------------------------------------------------

    def test_no_undeclared_body_key_in_the_ci_suite(self):
        """The real guard, over every file under shakenfist_ci/."""
        found = []
        checked = 0
        scanned = 0
        for dirpath, _, filenames in os.walk(CI_SUITE):
            for filename in sorted(filenames):
                if not filename.endswith('.py'):
                    continue
                path = os.path.join(dirpath, filename)
                with open(path, encoding='utf-8') as f:
                    source = f.read()
                scanned += 1
                findings, keys = audit_source(
                    source, self.routes, self.declared)
                checked += keys
                for lineno, method, rule, key in findings:
                    found.append(
                        '%s:%d sends %s to %s %s'
                        % (os.path.relpath(path, CI_SUITE), lineno, key,
                           method.upper(), rule))

        # A walk over a directory which is not there yields nothing and
        # raises nothing, and a reducer which stopped reading anything
        # would be just as quiet, so both are shown to be results
        # before an empty finding list is trusted.
        self.assertGreater(
            scanned, MINIMUM_SUITE_FILES,
            'The scan found %d Python files under %s, so an empty result '
            'below would mean nothing.' % (scanned, CI_SUITE))
        self.assertGreater(
            checked, MINIMUM_CHECKED_KEYS,
            'The scan compared only %d body keys against a declaration, '
            'which is too few to be reading this suite -- a request shape '
            'or a URL form it used to resolve has probably moved.'
            % checked)

        self.assertEqual(
            [], found,
            'A functional test sends a body key the endpoint does not '
            'declare. Request validation refuses the whole request with '
            '"<key>: not declared by this endpoint" and a 400, before the '
            'handler runs, so that test never reaches its assertions. '
            'Send the key the endpoint declares, or -- if the refusal is '
            'the property under test -- say so with an '
            '"# undeclared-body: <reason>" comment immediately above the '
            'call. Sites: %s' % '; '.join(found))

    def test_the_issuer_sites_which_hid_the_defect_are_covered(self):
        """Both ends of issue 5152's helper stay inside the audit.

        The create and the update are what the one shared body was sent
        to, and a reducer which stopped placing either of those URLs
        would pass the guard above while checking neither.
        """
        path = os.path.join(
            CI_SUITE, 'cluster_ci_tests', 'test_oidc_login.py')
        with open(path, encoding='utf-8') as f:
            source = f.read()
        tree = ast.parse(source)
        helpers = _helpers(tree)

        placed = {}
        for lineno, method, url, body in request_sites(tree):
            if body is None:
                continue
            keys = body_keys(body, helpers)
            if not keys:
                continue
            match = match_route(reduce_url(url, helpers), self.routes)
            if match:
                placed[(method, match[0])] = keys

        self.assertIn(('post', '/auth/issuers'), placed)
        self.assertIn(('put', '/auth/issuers/<issuer_name>'), placed)
        self.assertIn('name', placed[('post', '/auth/issuers')])
        self.assertNotIn('name', placed[('put', '/auth/issuers/<issuer_name>')])
