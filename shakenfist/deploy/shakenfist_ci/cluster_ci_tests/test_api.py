import requests
from shakenfist_ci import base


class TestOpenAPIJS(base.BaseNamespacedTestCase):
    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'openapijs'
        super().__init__(*args, **kwargs)

    def test_ui_js(self):
        # Ensure we can fetch the UI Javascript
        r = requests.get(
            f'{self.test_client.base_url}/flasgger_static/swagger-ui.css')
        self.assertEqual(200, r.status_code)

    def test_every_operation_publishes_the_global_503(self):
        # The unit suite asserts what swagger_helper() builds; this
        # asserts what a real cluster serves, which is what a generated
        # client reads. Every endpoint can answer 503 -- two decorators
        # in Resource.method_decorators do it before any handler runs --
        # and since issue 5030 both of them send a Retry-After, so the
        # declaration is on every operation rather than on the three
        # which happened to declare one themselves.
        r = requests.get(f'{self.test_client.base_url}/apispec_1.json')
        self.assertEqual(200, r.status_code)
        spec = r.json()

        paths = spec.get('paths', {})
        self.assertNotEqual(
            {}, paths,
            'The cluster served a specification with no paths in it, so '
            'nothing below this can mean anything.')

        wrong = []
        for path, methods in paths.items():
            for method, operation in methods.items():
                if not isinstance(operation, dict):
                    continue
                response = operation.get('responses', {}).get('503')
                if response is None:
                    wrong.append(f'{method} {path} declares no 503')
                elif 'Retry-After' not in response.get('description', ''):
                    wrong.append(
                        f'{method} {path} declares a 503 which does not '
                        'mention Retry-After')

        self.assertEqual([], wrong, '\n'.join(wrong))

    def test_namespace_delete_publishes_both_refusals(self):
        # A namespace delete refuses an instance and a network with two
        # different messages, because each is cleared by deleting a
        # different object, and one status code renders as one response
        # object -- so both messages have to appear in the one 400 the
        # cluster serves. It used to publish a third sentence naming
        # both causes at once, which no caller could match against what
        # the server actually returns (issue 5331).
        #
        # The strings are literals here for the reason
        # base.NAMESPACE_NOT_EMPTY is one: this suite talks to a
        # cluster over HTTP and never imports the server, so a shared
        # constant would prove the server agrees with itself rather
        # than with what it serves. test_namespace.py asserts the
        # returned half of the same contract.
        r = requests.get(f'{self.test_client.base_url}/apispec_1.json')
        self.assertEqual(200, r.status_code)

        operation = r.json()['paths'][
            '/auth/namespaces/{namespace}']['delete']
        description = operation['responses']['400']['description']

        for refusal in ('you cannot delete a namespace with instances',
                        'you cannot delete a namespace with networks'):
            self.assertIn(
                refusal, description,
                f'the published 400 does not quote {refusal!r}: '
                f'{description}')


class TestOutstandingOperationsBodyAll(base.BaseNamespacedTestCase):
    """Body-supplied ``all`` on the outstanding-operations endpoints.

    Issue 3629: these endpoints bound ``all`` to the query string only,
    but the shipped client serialises every request -- including GETs --
    to a JSON body, so ``all=True`` sent the only way the client can
    send it was silently dropped and completed operations never appeared
    in the response. The client's wrapper for the network endpoint sends
    ``all`` in a JSON body, which is exactly the path that was broken, so
    reading through the wrapper is the test. The query-string form stays
    a raw ``_request_url`` because the client never sends it.
    """

    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'outstandingops'
        super().__init__(*args, **kwargs)

    def test_network_outstanding_operations_body_all(self):
        net = self.test_client.allocate_network(
            '192.168.242.0/24', True, True, '%s-net' % self.namespace)
        self._await_networks_ready([net['uuid']])
        self._await_network_operations_complete(net['uuid'])

        url = '/networks/%s/clusteroperations' % net['uuid']

        # Creating the network enqueued at least one cluster operation
        # and every one of them has completed, so a body-supplied
        # all=True must reveal completed operations. Before the fix the
        # body value was dropped and this answered outstanding-only.
        every = self.test_client.get_network_clusteroperations(
            net['uuid'], all=True)
        completed = [op['uuid'] for op in every
                     if op['state'] in ('complete', 'deleted', 'abort')]
        self.assertNotEqual(
            [], completed,
            'all=True in the request body did not reveal any completed '
            'operations: %s' % every)
        for op in every:
            self.assertIn('observational', op)

        # The query string form must keep working too.
        every_by_query = self.test_client._request_url(
            'GET', url + '?all=true').json()
        self.assertNotEqual(
            [], [op for op in every_by_query
                 if op['state'] in ('complete', 'deleted', 'abort')])

        # And without all, terminal operations stay hidden. A fresh
        # operation from a background sweep may legitimately appear
        # here, so assert only that the completed ones are absent.
        outstanding = self.test_client.get_network_clusteroperations(
            net['uuid'])
        for op in outstanding:
            self.assertNotIn(op['uuid'], completed)
