# Copyright 2026 Michael Still and contributors
"""The shape holds suite names real client verbs, and waits where it must.

``cluster_ci_tests/test_shape_holds.py`` is the only thing anywhere which
reads a real message from the peer on the holds and placement-query
surface. Every other check of those contracts is a fixture: the client
pins the URLs and field names with ``assert_called_with`` and the server
pins them with handler unit tests, each written from the same
understanding that wrote its own code, so a contract can be wrong in
both repositories and green in both (issue 5387).

That makes the functional file load bearing, and it has two failure
modes which do not show up until a merge-queue run -- the cluster lanes
are skipped on ``pull_request``, which ``coding_rules.md`` documents
with the federation test that died in ``setUp`` for four commits:

* **A verb which does not exist.** The suite names ``apiclient`` methods
  nothing in this repository can import, so a typo or a verb renamed
  next door is an ``AttributeError`` rather than an answer. This cannot
  check that the names exist in the installed client, only that the
  suite still names the ones it was written against -- which is drift
  inside this repository, not skew against a client.
* **A success assertion which does not wait.** Creating a claim,
  booking inside one and asking whether a shape fits are all answered
  against capacity the file never reserved, which the rest of the
  cluster suite is free to be holding. A success asserted without a
  wait is a coin flip on sibling timing (issue 3907), and a refusal
  asserted *with* one retries away the very refusal under test.

Source is parsed with ``ast`` rather than imported, following
``test_ci_claims_headroom.py``: the functional suite imports
``shakenfist_client``, which is not a test dependency of this
repository.
"""

import ast
import os

from shakenfist.tests import base


REPO_PACKAGE = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
CI_SUITE = os.path.join(REPO_PACKAGE, 'deploy', 'shakenfist_ci')

HOLDS_TEST_PATH = os.path.join(
    CI_SUITE, 'cluster_ci_tests', 'test_shape_holds.py')


# The apiclient methods the holds suite dispatches to, duplicated from
# client-python rather than imported for the reason the docstring gives.
# The three hold verbs and the dry run are the surface issue 5387 is
# about; check_capability is how a client feature-detects both halves of
# it, and the claim verbs are what a hold hangs off.
HOLD_VERBS = (
    'get_namespace_claim_holds',
    'book_namespace_claim_holds',
    'release_namespace_claim_hold',
)
PLACEMENT_VERBS = (
    'check_placement',
)
SUPPORTING_VERBS = (
    'check_capability',
    'create_namespace_claim',
    'delete_namespace_claim',
    'get_cluster_resources',
    'get_instance',
    'get_instances',
    'delete_instance',
)

# The capability tokens the suite asserts against a real root page. Held
# to their spelling here as well, because the server advertises them as
# literals too (``external_api/app.py``) and a token is matched whole:
# a one-character drift on either side is a client which silently
# degrades to having no such feature.
CAPABILITY_TOKENS = ('claim-shape-holds', 'placement-query')

# The helpers whose whole job is to wait out a cluster which is full
# right now. Each must contain a deadline built from the suite's shared
# headroom wait rather than a number of its own: two independent 420s
# which have to stay equal are coupled by nothing but a comment, and a
# comment does not fail when one of them moves.
WAITING_HELPERS = {
    '_create_claim': ['APIException'],
    '_book_holds': ['InsufficientResourcesException'],
    '_check_placement_awaiting_headroom': [],
}


class HoldsSuiteSourceTestCase(base.ShakenFistTestCase):
    """Shared AST access to the functional holds suite."""

    def _tree(self):
        with open(HOLDS_TEST_PATH) as f:
            return ast.parse(f.read())

    def _function(self, tree, name):
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == name:
                return node
        self.fail(
            '%s defines no function %s, so this guard is looking at the '
            'wrong code and cannot be trusted.' % (HOLDS_TEST_PATH, name))

    def _client_attributes(self, node):
        """Every attribute read off a client in this subtree.

        The suite reaches its clients as ``self.system_client`` and
        ``self.test_client``, both set up by the base classes, so a
        client call is an attribute of an attribute of ``self``.
        """
        names = set()
        for attribute in ast.walk(node):
            if not isinstance(attribute, ast.Attribute):
                continue
            inner = attribute.value
            if (isinstance(inner, ast.Attribute)
                    and isinstance(inner.value, ast.Name)
                    and inner.value.id == 'self'
                    and inner.attr.endswith('_client')):
                names.add(attribute.attr)
        return names


class HoldsSuiteDispatchTestCase(HoldsSuiteSourceTestCase):
    """The suite names the verbs it was written against, and no others."""

    def test_every_client_call_is_a_known_verb(self):
        expected = set(HOLD_VERBS) | set(PLACEMENT_VERBS) | set(
            SUPPORTING_VERBS)
        observed = self._client_attributes(self._tree())
        self.assertEqual(
            expected, observed,
            'The shape holds suite calls a different set of client methods '
            'than it was written against. A name which is not a verb fails '
            'with AttributeError, which nothing in that file catches, and '
            'only in a merge-queue run.')

    def test_each_hold_verb_is_actually_exercised(self):
        """Book, list and release each appear, not just the ones in a helper.

        Named individually rather than relying on the set comparison
        above, because that assertion passes just as well if a verb is
        dropped from the suite and from the expectation in the same
        edit. These three are the surface the issue is about.
        """
        observed = self._client_attributes(self._tree())
        for verb in HOLD_VERBS + PLACEMENT_VERBS:
            self.assertIn(
                verb, observed,
                'Nothing in the shape holds suite calls %s, so that verb '
                'has no functional coverage again.' % verb)

    def test_creates_pass_the_hold_keyword(self):
        """The create keyword is a contract name too, and invisible above.

        Creates go through ``self.create_instance()``, not a client
        attribute, so ``_client_attributes()`` never sees ``hold=``.
        """
        keywords = set()
        for call in ast.walk(self._tree()):
            if (isinstance(call, ast.Call)
                    and isinstance(call.func, ast.Attribute)
                    and call.func.attr == 'create_instance'):
                keywords.update(k.arg for k in call.keywords)
        self.assertIn(
            'hold', keywords,
            'No create in the shape holds suite passes hold=, so the '
            'keyword the retained-hold contract rides on is unexercised.')

    def test_no_call_to_request_url_remains(self):
        """Every request goes through a verb, not past it.

        ``_request_url()`` reaches the endpoint without touching the
        client's own surface, which is exactly the coverage this file
        exists to provide -- a request built by hand proves the server
        and nothing about the peer.
        """
        raw = [
            call for call in ast.walk(self._tree())
            if isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and call.func.attr == '_request_url']
        self.assertEqual(
            [], raw,
            'The shape holds suite calls _request_url(), so some request in '
            'it reaches past the client verbs it is meant to defend.')

    def test_the_suite_names_each_capability_token(self):
        """Only that the suite spells each token, not that the server does."""
        literals = {
            node.value for node in ast.walk(self._tree())
            if isinstance(node, ast.Constant) and isinstance(node.value, str)}
        for token in CAPABILITY_TOKENS:
            self.assertIn(
                token, literals,
                'The shape holds suite does not name the %s capability, so '
                'nothing asserts that a real cluster advertises it.' % token)


class HoldsSuiteHeadroomTestCase(HoldsSuiteSourceTestCase):
    """Success assertions wait, and refusal assertions do not."""

    def _names_used(self, node):
        return {
            attribute.attr for attribute in ast.walk(node)
            if isinstance(attribute, ast.Attribute)}

    def test_the_waiting_helpers_use_the_shared_headroom_wait(self):
        tree = self._tree()
        for helper in WAITING_HELPERS:
            used = self._names_used(self._function(tree, helper))
            self.assertIn(
                'CLUSTER_HEADROOM_WAIT', used,
                '%s does not build its deadline from base.'
                'CLUSTER_HEADROOM_WAIT, so a success it asserts is a coin '
                'flip on what the rest of the suite is holding (issue '
                '3907), or is waiting for a different length of time than '
                'every other wait in the suite.' % helper)
            self.assertIn(
                'CAPACITY_POLL_INTERVAL', used,
                '%s does not pace its retries with base.'
                'CAPACITY_POLL_INTERVAL, so it either spins on a full '
                'cluster or carries a poll interval of its own.' % helper)

    def test_the_waiting_helpers_only_wait_out_a_capacity_refusal(self):
        """Only a transient refusal is waited out, and nothing else.

        A booking can also be refused 409 (the claim is no longer
        active) and 404, neither of which a wait clears. Booking waits
        out the capacity exception alone. A claim create also answers
        503 before the first reconcile pass, so it catches the family
        but re-raises any status outside CLAIM_TRANSIENT_STATUSES;
        a helper which swallowed the rest would turn a clear failure
        into a seven minute one.
        """
        tree = self._tree()
        for helper in WAITING_HELPERS:
            caught = [
                handler.type for handler in ast.walk(self._function(
                    tree, helper))
                if isinstance(handler, ast.ExceptHandler)]
            names = [
                node.attr if isinstance(node, ast.Attribute)
                else ast.dump(node) for node in caught]
            self.assertEqual(
                WAITING_HELPERS[helper], names,
                '%s waits out something other than a capacity refusal, or '
                'waits out nothing: it catches %s.' % (helper, names))
        self.assertIn(
            'CLAIM_TRANSIENT_STATUSES',
            {n.id for n in ast.walk(self._function(tree, '_create_claim'))
             if isinstance(n, ast.Name)},
            '_create_claim() catches the whole API exception family but '
            'does not filter it by CLAIM_TRANSIENT_STATUSES.')
