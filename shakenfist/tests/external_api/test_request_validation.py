# Copyright 2019 Michael Still and contributors

"""Request validation, in both of its modes.

The layer first shipped observing and rejecting nothing; the default
for API_VALIDATION_MODE is now 'enforce', which is what the
EnforcedValidationTestCase class at the bottom of this file pins.
The warn-mode properties above it are still worth keeping -- 'warn'
is the operator's rollback, and its promise is that no request behaves
differently than it does with the layer switched off -- so each of
those tests sets the mode it is about rather than relying on a default
which has moved.

The `except TypeError` arm which used to answer a handler's rejected
kwargs as a 400 in the interpreter's own words has since been deleted,
so that promise is now kept against a 500 rather than against that
400. The mode did not change; what a request the mode declines to
intervene in answers did.
"""

import json
import time
from unittest import mock

from marshmallow import ValidationError
import shakenfist_utilities.api as sf_utils_api
import werkzeug

from shakenfist import baseobject
from shakenfist import exceptions
from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.config import config
from shakenfist.external_api import app as external_api
from shakenfist.external_api import base as api_base
from shakenfist.external_api import instance as instance_api
from shakenfist.external_api import validation
from shakenfist.instance import Instance
from shakenfist.tests import base
from shakenfist.tests.mock_mariadb import MockMariaDB


class RequestValidationTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        external_api.TESTING = True
        external_api.app.testing = True

        self.saved_node_uuid = config.NODE_UUID
        self.saved_mode = config.API_VALIDATION_MODE
        config.NODE_UUID = 'test-node-uuid'
        self.addCleanup(self._restore)

        self.client = external_api.app.test_client()
        self.namespace = mock.MagicMock()
        self.namespace.uuid = 'ns-uuid'

    def _restore(self):
        config.NODE_UUID = self.saved_node_uuid
        config.API_VALIDATION_MODE = self.saved_mode

    def _post_auth(self, body):
        """POST /auth, which is @public and declares two body parameters.

        Public so no token is needed, and the namespace lookup is
        mocked so the request reaches its handler rather than being
        short-circuited into a 404 -- which is itself one of the things
        this phase measures.
        """
        findings = []
        real = validation.check

        def spy(*args, **kwargs):
            out = real(*args, **kwargs)
            findings.extend(out)
            return out

        # The rate limit counter is mocked for the same reason the
        # namespace lookup is: this class sets up no database at all,
        # and what it measures is which findings validation produces.
        # Only a request which gets past the argument checks reaches the
        # counter, so this matters to the clean case alone -- a request
        # validation refuses never gets that far.
        with mock.patch.object(validation, 'check', spy), \
                mock.patch('shakenfist.mariadb.count_federated_attempt',
                           return_value=1), \
                mock.patch('shakenfist.namespace.Namespace.from_db',
                           return_value=self.namespace):
            response = self.client.post('/auth', json=body)
        return response, findings

    def test_warn_mode_changes_no_response(self):
        """The promise 'warn' still makes, now that it is the rollback.

        A body carrying an undeclared key produces a finding and the
        layer then stands aside: the response is whatever the same
        request produces with the layer switched off, which
        test_off_mode_disables_the_layer asserts is this same 500.
        Warn observes and never answers, and that is unchanged -- which
        is why this test still carries the name it does.

        What the underlying request answers *did* change. An undeclared
        key used to reach the handler, fail the kwargs merge with a
        TypeError, and handle_authorization_exceptions turned that into
        a 400 carrying the interpreter's own words. That is the defect
        of issue 3612, and leaving it in the one mode an operator can
        reach by rolling enforcement back would have preserved it behind
        a flag. The arm is gone, so a request whose kwargs its handler
        cannot accept is now answered as what it has always been
        underneath: an unhandled server side exception, recorded on
        disk and answered as a 500. An operator rolling back is buying
        "requests that were working keep working", not a tidier error
        for requests that were already being refused.

        The five metadata delete handlers are one of the things the
        rollback does not undo at all: they no longer accept the
        `value` kwarg they used to ignore, in any mode. That was
        UNDECLARED_BY_DESIGN's last entry, and removing it is what
        emptied the set. The three handler guards on POST /instances'
        structured parameters (a diskspec with neither size nor base, a
        null networkspec network_uuid, a null videospec model or memory)
        are three more, and `test_nested_sweep.py`'s
        `NestedSweepWarnTestCase` is where they are measured.
        """
        config.API_VALIDATION_MODE = 'warn'

        response, findings = self._post_auth(
            {'namespace': 'sys', 'key': 'k', 'zzz': 1})

        self.assertEqual(
            [validation.UNKNOWN_PARAMETER], [f.reason for f in findings])
        self.assertEqual(500, response.status_code)
        body = response.get_json()
        self.assertEqual(500, body['status'])
        # And the layer itself did not answer. Its refusal names the
        # parameter, so the absence of that is what separates "warn
        # observed and stood aside" from "warn rejected" -- which a
        # status code on its own cannot say.
        self.assertNotIn('not declared by this endpoint', body['error'])
        # The body is the opaque one every 500 carries -- a bare
        # 'server error' naming no exception -- not merely "not the 400
        # that used to be here". Warn is
        # precisely the mode where a handler-raised TypeError still
        # happens, so it is where a regression in
        # suppress_exceptions_to_client leaking interpreter text back
        # into the response would first show up.
        self.assertEqual('server error', body['error'])
        raw = response.get_data(as_text=True)
        for fragment in INTERPRETER_TEXT:
            self.assertNotIn(
                fragment, raw,
                'the server error leaked interpreter text: %s' % raw)

    def test_a_clean_request_produces_no_findings(self):
        """Otherwise every request is a finding and the log says nothing."""
        response, findings = self._post_auth({'namespace': 'sys', 'key': 'k'})

        self.assertEqual([], findings)
        # 401 because the mocked namespace has no matching key. What
        # matters is that validation did not intervene.
        self.assertEqual(401, response.status_code)

    def test_a_body_uuid_is_an_ordinary_undeclared_parameter(self):
        """The passed_uuid remap is gone.

        log_request renamed a body `uuid` to a kwarg no handler in the
        tree accepts and no declaration names, so `{"uuid": ...}` was a
        guaranteed 400 carrying interpreter text on every endpoint --
        not a dodge of the body-path collision it was taken for.
        Reported as what it is instead.
        """
        _, findings = self._post_auth(
            {'namespace': 'sys', 'key': 'k', 'uuid': 'x'})

        self.assertEqual(
            [(validation.UNKNOWN_PARAMETER, 'uuid')],
            [(f.reason, f.parameter) for f in findings])

    def test_a_wrong_type_is_reported(self):
        config.API_VALIDATION_MODE = 'warn'

        response, findings = self._post_auth(
            {'namespace': 'sys', 'key': 5})

        self.assertEqual(
            [(validation.TYPE_MISMATCH, 'key')],
            [(f.reason, f.parameter) for f in findings])
        # Unchanged: the handler's own guard answered, not validation.
        self.assertEqual(400, response.status_code)

    def test_a_finding_records_the_type_and_never_the_value(self):
        """A finding records the offending value's type and never the
        value, which may be user data. Several of these routes carry
        credentials, which is why log_request drops the whole body on
        one rather than naming fields."""
        _, findings = self._post_auth({'namespace': 'sys', 'key': 5})

        fields = findings[0].fields()
        self.assertEqual('int', fields['validation-value-type'])
        self.assertNotIn(
            '5', str(fields), 'a finding must not carry the value')

    def test_enforce_mode_answers_in_the_api_error_shape(self):
        """The enforce switch, present from the start so turning
        enforcement on was configuration rather than a code change.
        webargs' own 422 shape is not what this API returns."""
        config.API_VALIDATION_MODE = 'enforce'

        response, _ = self._post_auth(
            {'namespace': 'sys', 'key': 'k', 'zzz': 1})

        self.assertEqual(400, response.status_code)
        body = response.get_json()
        self.assertEqual(400, body['status'])
        self.assertTrue(body['error'].startswith('zzz: '), body['error'])
        self.assertNotIn('unexpected keyword argument', body['error'])

    def test_enforce_mode_rejects_missing_required(self):
        """Missing-required is enforced like any other reason. An
        omitted `key` on POST /auth used to answer the handler's own
        `missing key in request`, and this test used to pin that as
        `never rejects`. With validate_request no longer filtering
        MISSING_REQUIRED out, it is the same generic refusal every other
        reason produces, naming the parameter and never reaching the
        handler.
        """
        config.API_VALIDATION_MODE = 'enforce'

        response, findings = self._post_auth({'namespace': 'sys'})

        self.assertEqual(
            [(validation.MISSING_REQUIRED, 'key')],
            [(f.reason, f.parameter) for f in findings])
        self.assertEqual(400, response.status_code)
        self.assertEqual(
            'key: declared required but not supplied',
            response.get_json()['error'])

    def test_enforce_mode_rejects_an_explicit_null_the_same_way(self):
        """A caller who sends `{"key": null}` gets the same refusal as
        one who sends no `key` at all -- both tell the handler nothing,
        and every compiled field is `allow_none=True` (see _field()'s
        docstring), so without this a null would slip past both the
        required check (the key is present) and the schema check (null
        is accepted) and reach the handler as the very thing #4167
        described.
        """
        config.API_VALIDATION_MODE = 'enforce'

        response, findings = self._post_auth({'namespace': 'sys', 'key': None})

        self.assertEqual(
            [(validation.MISSING_REQUIRED, 'key')],
            [(f.reason, f.parameter) for f in findings])
        self.assertEqual(400, response.status_code)
        self.assertEqual(
            'key: declared required but not supplied',
            response.get_json()['error'])

    def test_warn_mode_still_answers_the_handlers_own_message(self):
        """The rollback promise, pinned directly: an operator rolled
        back to 'warn' gets the exact response a caller got before
        required-ness was enforced -- the handler's own guard, in its
        own words, with the finding recorded and logged rather than
        acted on.
        RequiredSweepTestCase makes the same assertion for all 76
        declarations, including the `faults` population this single
        example cannot reach without that file's fixtures; this one is
        the readable pin for the `guarded` case the step 3 brief names.
        """
        config.API_VALIDATION_MODE = 'warn'

        response, findings = self._post_auth({'namespace': 'sys'})

        self.assertIn(
            validation.MISSING_REQUIRED, [f.reason for f in findings])
        self.assertEqual(400, response.status_code)
        self.assertEqual(
            'missing key in request', response.get_json()['error'])

    def test_off_mode_disables_the_layer(self):
        """The operator's safety valve: if the layer itself becomes the
        problem -- log volume being the foreseeable case -- it can be
        turned off without a downgrade. Off means check() never runs,
        not merely that findings are discarded.

        So the response is the request's own, with nothing of the layer
        in it. With the `except TypeError` arm deleted, a body key the
        handler cannot accept is no longer converted into a 400 carrying
        the interpreter's words, and is instead recorded and answered as
        the 500 it always was underneath. The status
        asserted here is identical to warn's, which is the point --
        warn observes and off does not look, and neither answers.
        """
        config.API_VALIDATION_MODE = 'off'

        response, findings = self._post_auth(
            {'namespace': 'sys', 'key': 'k', 'zzz': 1})

        self.assertEqual([], findings)
        self.assertEqual(500, response.status_code)
        body = response.get_json()
        self.assertEqual(500, body['status'])
        # Nothing from the layer reached the caller, in either mode.
        self.assertNotIn('not declared by this endpoint', body['error'])
        # Off means check() never runs at all, so this is the mode
        # least likely to be caught by the EnforcedValidationTestCase
        # sweep if suppress_exceptions_to_client ever regressed back to
        # leaking repr(e). Assert the same opaque shape as warn's.
        self.assertEqual('server error', body['error'])
        raw = response.get_data(as_text=True)
        for fragment in INTERPRETER_TEXT:
            self.assertNotIn(
                fragment, raw,
                'the server error leaked interpreter text: %s' % raw)

    def test_the_validator_does_not_refetch_the_body(self):
        """The validator reads the body log_request stashed, so it
        reports on exactly what the handler receives and a body which
        is not JSON is not paid for twice."""
        real = sf_utils_api.flask_get_post_body
        with mock.patch.object(
                sf_utils_api, 'flask_get_post_body',
                mock.Mock(wraps=real)) as spy, \
                mock.patch('shakenfist.namespace.Namespace.from_db',
                           return_value=self.namespace):
            self.client.post(
                '/auth', json={'namespace': 'sys', 'key': 'k'})

        self.assertEqual(1, spy.call_count)

    def test_check_is_pure(self):
        """The decision is separable from the request context, which is
        what lets the interesting cases be tested without one."""
        compiled = validation.CompiledEndpoint(
            body=None, query=None, path_names={'thing_ref'},
            required_names={'thing_ref'}, raw_body=False)

        self.assertEqual([], validation.check(compiled, {}, {}, set()))

        findings = validation.check(compiled, {}, {}, {'thing_ref'})
        self.assertEqual(
            [(validation.BODY_PATH_COLLISION, 'thing_ref')],
            [(f.reason, f.parameter) for f in findings])

    def test_check_tolerates_a_non_dict_body(self):
        """A warn-only layer must never raise from inside itself.

        log_request refuses a non-object body before validation runs,
        so a dict is what arrives in practice -- but check() is pure
        and independently callable, and iterating a list body on trust
        raised from inside the validator.
        """
        compiled = validation.CompiledEndpoint(
            body=None, query=None, path_names=set(),
            required_names=set(), raw_body=False)

        for body in (['ab', 'cd'], 'abc', 5, None):
            with self.subTest(body=body):
                self.assertEqual(
                    [], validation.check(compiled, body, {}, set()))

    def test_unknown_parameter_findings_are_capped(self):
        """Unknown body keys are bounded only by what a caller sends,
        and each finding is a log line shipped to centralised logging.
        The overflow is one summarising finding carrying the count, so
        the measurement still learns the request happened."""
        compiled = validation.CompiledEndpoint(
            body=None, query=None, path_names=set(),
            required_names=set(), raw_body=False)
        body = {'key%03d' % i: i for i in range(50)}

        findings = validation.check(compiled, body, {}, set())

        self.assertEqual(
            validation.MAX_UNKNOWN_PARAMETER_FINDINGS + 1, len(findings))
        overflow = findings[-1]
        self.assertEqual(validation.UNKNOWN_PARAMETER, overflow.reason)
        self.assertEqual('(overflow)', overflow.parameter)
        self.assertIn(
            '%d further undeclared keys'
            % (50 - validation.MAX_UNKNOWN_PARAMETER_FINDINGS),
            overflow.detail)

    def test_a_parameter_name_is_truncated(self):
        """The name is as client-supplied as the value on the
        unknown-parameter path: without a bound one request could put
        megabytes into a log line and, in enforce mode, into the
        response."""
        finding = validation.Finding(
            validation.UNKNOWN_PARAMETER, 'x' * 500, 'detail')

        self.assertEqual(
            validation.MAX_PARAMETER_NAME, len(finding.parameter))

    def test_control_characters_are_stripped_from_names(self):
        """The length bound alone would still let a newline in a key
        forge extra fields in a log line or, in enforce mode, in the
        response."""
        finding = validation.Finding(
            validation.UNKNOWN_PARAMETER, 'a\nfake-field=x\tb', 'detail')

        self.assertEqual('afake-field=xb', finding.parameter)

    def test_an_unrecognised_type_drops_its_bounds(self):
        """A Range validator on a Raw field raises TypeError from
        inside schema.validate() the moment it meets a value of an
        uncoercible Python type -- out through check() and out of the
        warn-only layer. An unrecognised type cannot meaningfully
        carry a bound, so the bound is dropped with the type."""
        compiled = validation.compile_parameters([
            {'in': 'body', 'name': 'payload', 'schema': {
                'type': 'object', 'properties': {
                    'thing': {'type': 'wibble', 'minimum': 1,
                              'maximum': 10}}}}])

        self.assertEqual([], list(
            compiled.body.fields['thing'].validators))
        # And the whole path is exercised: a value no Range could
        # compare against produces no findings and no exception.
        self.assertEqual(
            [], validation.check(
                compiled, {'thing': 'abc'}, {}, set()))

    def test_check_never_raises_even_if_a_schema_does(self):
        """The class-closing guarantee behind the instance above: if
        schema.validate() itself raises, the layer logs and reports
        nothing rather than changing the response."""
        compiled = validation.REGISTRY[('AuthEndpoint', 'post')]

        with mock.patch.object(
                type(compiled.body), 'validate',
                side_effect=TypeError('validator exploded')):
            self.assertEqual(
                [], validation.check(
                    compiled, {'namespace': 'sys', 'key': 'k'}, {}, set()))

    def test_two_endpoint_classes_with_one_name_are_refused(self):
        """The registry is keyed by bare class name, so a collision
        would silently validate one endpoint's requests against the
        other's schema -- and the completeness test collapses the
        duplicate on both sides of its comparison. Refused loudly at
        mount time instead."""
        first = type('CollidingEndpoint', (), {})
        second = type('CollidingEndpoint', (), {})

        class FakeView:
            pass

        view_a, view_b = FakeView(), FakeView()
        view_a.view_class, view_b.view_class = first, second

        class FakeApp:
            view_functions = {'a': view_a, 'b': view_b}

        self.assertRaises(
            exceptions.InvalidAPIDeclaration,
            validation.build_registry, FakeApp())

    def test_a_pattern_requires_the_whole_value_to_match(self):
        """Python's $ also matches before a trailing newline; ECMA-262's
        does not. The compiled validator uses fullmatch so 'value\\n'
        fails it exactly as it fails the published JSON Schema
        pattern."""
        compiled = validation.compile_parameters([
            {'in': 'body', 'name': 'payload', 'schema': {
                'type': 'object', 'properties': {
                    'thing': {'type': 'string', 'pattern': '^a+$'}}}}])

        self.assertEqual(
            [], validation.check(compiled, {'thing': 'aaa'}, {}, set()))
        findings = validation.check(compiled, {'thing': 'aaa\n'}, {}, set())
        self.assertEqual(
            [(validation.TYPE_MISMATCH, 'thing')],
            [(f.reason, f.parameter) for f in findings])

    def test_a_body_supplied_query_parameter_is_type_checked(self):
        """The shipped client serialises every request to a JSON body
        and never builds a query string, so a query-declared parameter
        checked against the query string alone is never checked for
        the API's dominant caller. check() mirrors the json_or_query
        loader's merged, body-authoritative view instead."""
        compiled = validation.REGISTRY[
            ('InstanceOutstandingOperationsEndpoint', 'get')]
        self.assertIn('all', compiled.query.fields)

        findings = validation.check(
            compiled, {'all': 'banana'}, {}, set())

        self.assertEqual(
            [(validation.TYPE_MISMATCH, 'all')],
            [(f.reason, f.parameter) for f in findings])

    def test_a_raw_body_is_never_reported(self):
        """Upload bodies are bytes. Every key of a JSON body would
        otherwise be undeclared, so an upload would be one long finding
        in warn mode and rejected outright in enforce."""
        compiled = validation.REGISTRY[('UploadDataEndpoint', 'post')]

        self.assertTrue(compiled.raw_body)
        self.assertEqual(
            [], validation.check(compiled, {'anything': 1}, {}, set()))

    def test_undocumented_endpoints_are_not_validated(self):
        """Root, Livez and Readyz compile to nothing, and a request to
        one must pass through rather than fail a lookup."""
        self.assertNotIn(('Root', 'get'), validation.REGISTRY)

        self.assertEqual(200, self.client.get('/').status_code)

    def test_validation_is_innermost(self):
        """Restated here as well as in test_auth_universal, because this
        is the file which explains why: being innermost is what makes
        func a bound method, so the endpoint class is readable without
        depending on attribute propagation through decorators in
        base.py which predate functools.wraps."""
        self.assertEqual(
            api_base.validate_request,
            api_base.Resource.method_decorators[0])

    def test_webargs_failures_use_the_api_error_shape(self):
        """A webargs failure answers in this API's error shape.

        Before a webargs error handler was registered, webargs' default
        422 abort was swallowed into a 500 by
        suppress_exceptions_to_client's bare except -- so the four
        @use_kwargs sites answered a bad query parameter with a server
        error, a traceback in the log and an exception record on disk.
        Nothing about *what* is rejected changes.

        This exercises the handler in isolation, which asserts the
        response it builds and nothing about what a client sees; those
        have been shown to be different questions (see
        AuthenticatedStackTestCase). The request-level assertion lives
        in AuthenticatedValidationTestCase.
        """
        with external_api.app.test_request_context('/'):
            with self.assertRaises(werkzeug.exceptions.HTTPException) as caught:
                api_base._webargs_error(
                    ValidationError({'query': {'limit': ['Not a valid integer.']}}),
                    None, None, error_status_code=422, error_headers=None)

        response = caught.exception.get_response()
        self.assertEqual(400, response.status_code)
        self.assertEqual(
            {'error': 'limit: Not a valid integer.', 'status': 400},
            response.get_json())

    def test_a_non_object_body_is_still_a_400(self):
        """A JSON body which is not an object has always been a 400.

        An earlier form of the body-into-kwargs merge raised TypeError
        for one, which handle_authorization_exceptions used to answer as
        400. That arm is gone, so log_request returns the 400 itself and
        this test holds across both.
        dict.update would instead raise ValueError for most of these
        (a 500, since nothing catches ValueError) -- and would silently
        merge a list of two-character strings as key/value pairs, which
        is an unintended input path into the kwargs merge. The explicit
        guard keeps all of them a 400.
        """
        for payload in (['a', 'b'], 'abc', ['ab', 'cd'], 5):
            with self.subTest(payload=payload):
                response = self.client.post(
                    '/auth', data=json.dumps(payload),
                    content_type='application/json')

                self.assertEqual(400, response.status_code)
                self.assertEqual(
                    'the request body must be a JSON object',
                    response.get_json()['error'])

    def test_a_non_object_body_400_is_attributed(self):
        """The 400 above must still carry the attribution issue 4069
        added.

        This path used to raise TypeError, and
        handle_authorization_exceptions caught it, logging
        _authorization_failure_log(e).info('API request rejected as
        malformed') -- a line carrying request-id, method, path and
        remote-address so the rejection can be joined to the 'API
        request parsed' and audit records. Answering directly dropped
        that logging unless log_request emits it itself, which is what
        this pins.
        """
        # The RequestID middleware sets FLASK_REQUEST_ID from an
        # incoming X-Request-ID header (or generates one if absent), so
        # the header rather than environ_base is what actually pins the
        # value this test checks for -- environ_base is overwritten by
        # the middleware before the request reaches log_request.
        with mock.patch.object(api_base, 'LOG') as log:
            response = self.client.post(
                '/auth', data=json.dumps(['a', 'b']),
                content_type='application/json',
                headers={'X-Request-ID': 'req-non-object-400'},
                environ_base={'REMOTE_ADDR': '192.168.9.9'})

        self.assertEqual(400, response.status_code)

        # Exactly one attributed line, and nothing else: the request
        # is refused before log_request's own 'API request parsed'
        # line, and before any decorator further out gets a chance to
        # log anything of its own.
        self.assertEqual(1, log.with_fields.call_count)
        fields = log.with_fields.call_args[0][0]
        self.assertEqual('req-non-object-400', fields['request-id'])
        self.assertEqual('POST', fields['method'])
        self.assertEqual('/auth', fields['path'])
        self.assertEqual('192.168.9.9', fields['remote-address'])
        log.with_fields.return_value.info.assert_called_once_with(
            'API request rejected as malformed')

    def test_findings_are_emitted_with_the_response_status(self):
        """The after_request hook is the deliverable: a finding line
        carrying what the request returned anyway is what separates a
        rejection enforcement would introduce from a status code it
        would merely change.

        The status recorded here is the request's own, whatever it is.
        That is now a 500 for this input rather than the 400 the
        deleted `except TypeError` arm used to manufacture, which
        is precisely the sort of movement the field exists to make
        visible."""
        config.API_VALIDATION_MODE = 'warn'

        with mock.patch.object(external_api, 'LOG') as log:
            response, findings = self._post_auth(
                {'namespace': 'sys', 'key': 'k', 'zzz': 1})

        self.assertEqual(500, response.status_code)
        self.assertEqual(1, len(findings))

        emitted = [c.args[0] for c in log.with_fields.call_args_list
                   if 'validation-reason' in c.args[0]]
        self.assertEqual(1, len(emitted))
        self.assertEqual(
            validation.UNKNOWN_PARAMETER, emitted[0]['validation-reason'])
        self.assertEqual(500, emitted[0]['validation-response-status'])
        self.assertEqual('warn', emitted[0]['validation-mode'])

    def test_enforced_rejections_still_emit_their_findings(self):
        """An enforced rejection must not be silent in the log.

        An enforce branch which returns before the findings are stashed
        turns the measurement apparatus off at the exact moment
        enforcement is switched on -- when an operator most needs to see
        which parameter a refused request was refused for. That bug was
        written once and caught in review.
        """
        config.API_VALIDATION_MODE = 'enforce'

        with mock.patch.object(external_api, 'LOG') as log:
            response, _ = self._post_auth(
                {'namespace': 'sys', 'key': 'k', 'zzz': 1})

        self.assertEqual(400, response.status_code)
        self.assertTrue(
            response.get_json()['error'].startswith('zzz: '))

        emitted = [c.args[0] for c in log.with_fields.call_args_list
                   if 'validation-reason' in c.args[0]]
        self.assertEqual(1, len(emitted))
        self.assertEqual('enforce', emitted[0]['validation-mode'])
        self.assertEqual(400, emitted[0]['validation-response-status'])

    def test_credential_routes_redact_the_parameter_name(self):
        """/auth drops everything body-derived from its logs, and the
        finding line is a third body-reading logger: a buggy caller
        can put secret-bearing material in a key position, so the
        parameter name is redacted where the other two loggers drop
        the whole body. The reason code -- what the measurement needs
        -- still rides out."""
        with mock.patch.object(external_api, 'LOG') as log:
            response, _ = self._post_auth(
                {'namespace': 'sys', 'key': 'k', 'zzz': 1})

        self.assertEqual(400, response.status_code)
        emitted = [c.args[0] for c in log.with_fields.call_args_list
                   if 'validation-reason' in c.args[0]]
        self.assertEqual(1, len(emitted))
        self.assertEqual(
            validation.UNKNOWN_PARAMETER, emitted[0]['validation-reason'])
        self.assertEqual('*****', emitted[0]['validation-parameter'])
        self.assertNotIn('zzz', str(emitted[0]))

    def test_findings_do_not_leak_between_requests(self):
        """flask.g is request scoped by contract; this pins that a
        clean request after a finding-producing one emits nothing."""
        _, findings = self._post_auth(
            {'namespace': 'sys', 'key': 'k', 'zzz': 1})
        self.assertEqual(1, len(findings))

        with mock.patch.object(external_api, 'LOG') as log:
            _, findings = self._post_auth({'namespace': 'sys', 'key': 'k'})

        self.assertEqual([], findings)
        emitted = [c.args[0] for c in log.with_fields.call_args_list
                   if 'validation-reason' in c.args[0]]
        self.assertEqual([], emitted)


class AuthenticatedStackTestCase(base.ShakenFistTestCase):
    """A real authenticated client against the whole decorator stack.

    The deployed behaviour and the behaviour of a handler tested in
    isolation have been different answers here before: _webargs_error
    built a perfect 400 which suppress_exceptions_to_client then
    swallowed into a 500, and the unit test of _webargs_error passed.
    So both subclasses below drive a real request end to end and assert
    only what a client sees or what actually reached a spy.

    Carries no tests of its own: the two subclasses are the same
    fixture at the two modes that do something.
    """

    #: The mode this class's requests run in.
    mode = 'warn'

    def setUp(self):
        super().setUp()
        external_api.TESTING = True
        external_api.app.testing = True

        self.set_validation_mode(self.mode)

        self.mock_mariadb = MockMariaDB(self, node_count=1)
        self.mock_mariadb.setup()
        self.mock_mariadb.create_namespace('system', 'key1', 'bar')

        self.client = external_api.app.test_client()
        resp = self.client.post(
            '/auth',
            data=json.dumps({'namespace': 'system', 'key': 'bar'}))
        self.assertEqual(200, resp.status_code)
        self.token = 'Bearer %s' % resp.get_json()['access_token']

    def _spy_on_check(self):
        """Collect the findings check() produced, without changing them."""
        findings = []
        real = validation.check

        def spy(*args, **kwargs):
            out = real(*args, **kwargs)
            findings.extend(out)
            return out

        return findings, mock.patch.object(validation, 'check', spy)


class AuthenticatedValidationTestCase(AuthenticatedStackTestCase):
    """The properties 'warn' still promises, now that it is the
    rollback rather than the default: a finding changes nothing about
    the response."""

    mode = 'warn'

    def test_a_webargs_failure_answers_400_through_the_real_stack(self):
        """The whole journey: use_kwargs raises, _webargs_error aborts
        with a crafted response, record_exception declines to record
        it, and suppress_exceptions_to_client returns it instead of
        swallowing it into a 500."""
        with mock.patch.object(
                api_base.util_exceptions, 'record_exception') as recorded:
            response = self.client.get(
                '/blobs/00000000-0000-0000-0000-000000000000/data'
                '?limit=notanint',
                headers={'Authorization': self.token})

        self.assertEqual(400, response.status_code)
        self.assertEqual(
            {'error': 'limit: Not a valid integer.', 'status': 400},
            response.get_json())
        # A malformed query parameter is a client error, not something
        # to write under /srv/shakenfist/exceptions/ on every request.
        recorded.assert_not_called()

    def test_a_raw_body_is_not_parsed_as_json(self):
        """An upload body is arbitrary binary of arbitrary size, and
        flask_get_post_body() attempts two full JSON parses of a body
        which is not JSON. log_request pays that once today; the
        validator must not pay it again for a result check() would
        discard anyway."""
        real = sf_utils_api.flask_get_post_body
        with mock.patch.object(
                sf_utils_api, 'flask_get_post_body',
                mock.Mock(wraps=real)) as spy:
            self.client.post(
                '/upload/00000000-0000-0000-0000-000000000000',
                data=b'\x00\x01\x02 not json',
                headers={'Authorization': self.token})

        self.assertEqual(1, spy.call_count)

    def test_a_finding_on_a_successful_request_changes_nothing(self):
        """The phase's central promise, pinned on a 2xx.

        Every other warn-mode test lands on a request that was already
        failing, so none of them could catch the warn layer breaking
        traffic that works today -- and a finding on a 200 is exactly
        the population the warn window existed to size: a finding on a
        request nothing else refuses. A body key shadowing its own path
        parameter with the same value is a finding by construction and
        a no-op by construction, so the
        response must be byte for byte the response of the same
        request without the body.

        EnforcedValidationTestCase runs the same request the other way
        up: in 'enforce' this is the population that starts being
        refused, which is the whole contract change.
        """
        findings, patcher = self._spy_on_check()

        headers = {'Authorization': self.token}
        clean = self.client.get('/auth/namespaces/system', headers=headers)
        self.assertEqual(200, clean.status_code)

        with patcher:
            response = self.client.get(
                '/auth/namespaces/system',
                data=json.dumps({'namespace': 'system'}),
                content_type='application/json', headers=headers)

        self.assertEqual(
            [(validation.BODY_PATH_COLLISION, 'namespace')],
            [(f.reason, f.parameter) for f in findings])
        self.assertEqual(200, response.status_code)
        self.assertEqual(clean.get_data(), response.get_data())

    def test_a_body_path_collision_is_recorded_through_the_stack(self):
        """The log_request -> flask.g -> validate_request hand-off,
        driven by a real request rather than a hand-constructed
        CompiledEndpoint: a body key shadowing a path parameter is
        recorded where the overwrite happens and reported by the
        validator which runs after it."""
        findings, patcher = self._spy_on_check()

        with patcher:
            response = self.client.delete(
                '/instances/nosuchinstance',
                data=json.dumps({'instance_ref': 'adifferentinstance'}),
                content_type='application/json',
                headers={'Authorization': self.token})

        self.assertIn(
            (validation.BODY_PATH_COLLISION, 'instance_ref'),
            [(f.reason, f.parameter) for f in findings])
        # And warn mode changed nothing: the handler's own 404 answered.
        self.assertEqual(404, response.status_code)


# Text which can only have come from the Python interpreter rather than
# from this API's own vocabulary. The motivating defect of this whole
# layer is `{"error": "InstancesEndpoint.get() got an unexpected
# keyword argument 'banana'", "status": 400}`
# -- a caller learning a class name, a method
# name and the fact that kwargs are merged into a call. Asserted as an
# explicit list rather than by reading the message, because "I looked at
# it and it seemed fine" is not a check that survives a refactor, and
# the leak this closes has now been re-read as acceptable twice.
#
# Each entry names a distinct kind of leak: the TypeError text itself,
# a stack, an exception class, an endpoint class name, a repr, and a
# source path.
#
# shakenfist/deploy/shakenfist_ci/cluster_ci_tests/test_api_validation.py
# asserts the same property against a real cluster and carries a subset
# of this list, because that suite runs from an installed package and
# cannot import this one. A marker added here belongs there too.
INTERPRETER_TEXT = [
    'got an unexpected keyword argument',
    'unexpected keyword',
    'positional argument',
    'Traceback',
    'TypeError',
    'Endpoint',
    'object at 0x',
    '.py',
    'shakenfist/',
]


class EnforcedValidationTestCase(AuthenticatedStackTestCase):
    """What enforcement means, at request level.

    'enforce' is the default, so this is the behaviour every deployment
    gets. Every test here drives a real authenticated request through
    the whole decorator stack for the reason the parent class
    documents: unit tests which exercise components in isolation have
    missed defects in how those components compose.
    """

    mode = 'enforce'

    def setUp(self):
        super().setUp()

        # An instance with a ready agent, for the one test here which
        # needs a handler that accepts an omission rather than refusing
        # it. Built here rather than in the parent because only this
        # class uses it, and a fixture every test pays for is a fixture
        # every test can be broken by.
        self.instance = self.mock_mariadb.create_instance(
            'validationfixture', namespace='system',
            set_state=dbo.STATE_CREATED)
        agent_state = mock.patch.object(
            Instance, 'agent_state', new_callable=mock.PropertyMock,
            return_value=baseobject.State(
                value='ready', update_time=time.time()))
        agent_state.start()
        self.addCleanup(agent_state.stop)

    def assertNoInterpreterText(self, response):
        """The absence, asserted positively.

        Against the whole response body rather than the error string,
        so a leak into any other field is caught too.
        """
        body = response.get_data(as_text=True)
        for fragment in INTERPRETER_TEXT:
            self.assertNotIn(
                fragment, body,
                'the refusal leaked interpreter text: %s' % body)

    def test_an_undeclared_body_key_is_refused_by_name(self):
        """An undeclared body key is refused by name, which is the
        defect the whole validation effort exists to close.

        This is the exact request the confirmatory reading before the
        enforce flip sent to sfcbr on 2026-09-08, which answered
        `InstancesEndpoint.get() got an unexpected keyword argument
        'banana'`. The response asserted here is what replaces it.
        """
        findings, patcher = self._spy_on_check()

        with patcher:
            response = self.client.get(
                '/instances',
                data=json.dumps({'banana': 'yellow'}),
                content_type='application/json',
                headers={'Authorization': self.token})

        self.assertEqual(
            [(validation.UNKNOWN_PARAMETER, 'banana')],
            [(f.reason, f.parameter) for f in findings])
        self.assertEqual(400, response.status_code)
        self.assertEqual(
            {'error': 'banana: not declared by this endpoint', 'status': 400},
            response.get_json())
        self.assertNoInterpreterText(response)

    def test_a_handler_internal_type_error_is_a_recorded_500(self):
        """The removal, asserted.

        The `except TypeError` arm is gone from
        handle_authorization_exceptions. A deletion is the change a
        suite is least likely to notice, and restoring that arm would
        silently reinstate the interpreter-text leak it took a long
        series of changes to close, so the property it establishes is
        pinned here:
        a TypeError raised inside a handler is a server fault, recorded
        and answered as a 500, and never a 400 telling the caller
        something about the call it made.

        The request itself is well formed and produces no findings --
        this is not the validation layer's path. The TypeError is a
        real one from the interpreter rather than one constructed for
        the test, raised where a handler's own bug would raise it, so
        the message being asserted about is the shape a handler
        actually produces.

        On what the body carries. Every INTERPRETER_TEXT marker is
        asserted absent, with no exemption: suppress_exceptions_to_client
        no longer puts `repr(e)` in the body,
        so the generic 500 path no longer leaks the exception class
        name either. The caller learns no endpoint class, no method
        name, no traceback, no source path and no exception class, and
        is told only that this was a server error rather than their
        bad request.
        """
        findings, patcher = self._spy_on_check()

        def raise_a_real_type_error(*args, **kwargs):
            # Not TypeError('...') by hand: comparing incomparable
            # types is how a handler bug actually reaches this path,
            # and the interpreter writes the message.
            return sorted(['a', 1])

        with patcher, mock.patch(
                'shakenfist.external_api.instance.instance.Instances',
                side_effect=raise_a_real_type_error), \
                mock.patch.object(
                    api_base.util_exceptions, 'record_exception',
                    return_value={'exception-record': 'test'}) as recorded:
            response = self.client.get(
                '/instances', headers={'Authorization': self.token})

        self.assertEqual([], findings)
        self.assertEqual(500, response.status_code, response.get_json())
        body = response.get_json()
        self.assertEqual(500, body['status'])
        self.assertEqual('server error', body['error'])

        # Recorded rather than swallowed: the operator gets a file
        # under /srv/shakenfist/exceptions/ for a fault the caller is
        # told nothing useful about, which is the trade a rollback to
        # warn or off deliberately makes.
        self.assertEqual(1, recorded.call_count)

        raw = response.get_data(as_text=True)
        for fragment in INTERPRETER_TEXT:
            self.assertNotIn(
                fragment, raw,
                'the server error leaked interpreter text: %s' % raw)

    def test_an_omitted_required_parameter_is_refused_by_name(self):
        """Required-ness is enforced now: the filter which used to keep
        a missing-required finding out of the enforce branch is gone,
        and this is the request it used to wave through.

        `command_line` on the agent execute route was step 3's example
        of a declaration that is right while the handler is lenient --
        omitting it used to queue an `execute` operation whose
        commandline is null, a 200 the guest agent could only fail on.
        Enforcement means the request never reaches that handler at
        all: the finding is still produced (asserted below, so this
        test would fail just as loudly if `command_line` stopped being
        declared required), but it is now grounds for rejection rather
        than telemetry for it.
        """
        findings, patcher = self._spy_on_check()

        with patcher:
            response = self.client.post(
                '/instances/%s/agent/execute' % self.instance.uuid,
                data=json.dumps({}),
                content_type='application/json',
                headers={'Authorization': self.token})

        self.assertEqual(
            [(validation.MISSING_REQUIRED, 'command_line')],
            [(f.reason, f.parameter) for f in findings])
        self.assertEqual(400, response.status_code, response.get_json())
        self.assertEqual(
            {'error': 'command_line: declared required but not supplied',
             'status': 400},
            response.get_json())

    def test_an_explicit_null_is_refused_the_same_way(self):
        """`{"command_line": null}` tells the agent operation exactly
        as little as omitting `command_line` altogether, so it must be
        refused identically rather than reaching the handler and
        queuing the same broken operation this phase closed the
        omission path on.
        """
        findings, patcher = self._spy_on_check()

        with patcher:
            response = self.client.post(
                '/instances/%s/agent/execute' % self.instance.uuid,
                data=json.dumps({'command_line': None}),
                content_type='application/json',
                headers={'Authorization': self.token})

        self.assertEqual(
            [(validation.MISSING_REQUIRED, 'command_line')],
            [(f.reason, f.parameter) for f in findings])
        self.assertEqual(400, response.status_code, response.get_json())
        self.assertEqual(
            {'error': 'command_line: declared required but not supplied',
             'status': 400},
            response.get_json())

    def test_a_body_key_colliding_with_a_path_parameter_is_refused(self):
        """A body key colliding with a path parameter is refused. The
        warn window observed none of these, so this is the one piece of
        enforcement switched on without a population behind it -- which
        makes a test the only evidence it works.

        In 'warn' this same request reaches the handler and answers the
        404 that AuthenticatedValidationTestCase pins. Enforcement
        answers first, which is the status code change the release note
        has to state.
        """
        findings, patcher = self._spy_on_check()

        with patcher:
            response = self.client.delete(
                '/instances/nosuchinstance',
                data=json.dumps({'instance_ref': 'adifferentinstance'}),
                content_type='application/json',
                headers={'Authorization': self.token})

        self.assertIn(
            (validation.BODY_PATH_COLLISION, 'instance_ref'),
            [(f.reason, f.parameter) for f in findings])
        self.assertEqual(400, response.status_code)
        self.assertEqual(
            {'error': 'instance_ref: a body key of this name overwrote the '
                      'URL path parameter',
             'status': 400},
            response.get_json())
        self.assertNoInterpreterText(response)

    def test_a_finding_on_a_request_which_would_have_succeeded_refuses_it(self):
        """The contract change, pinned on a 2xx.

        Its warn-mode twin above proves this exact request answers 200
        with the body unchanged, so the clean 200 asserted first is not
        an assumption -- it is the same request without the offending
        body key, taken in the same fixture.
        """
        headers = {'Authorization': self.token}
        clean = self.client.get('/auth/namespaces/system', headers=headers)
        self.assertEqual(200, clean.status_code)

        findings, patcher = self._spy_on_check()
        with patcher:
            response = self.client.get(
                '/auth/namespaces/system',
                data=json.dumps({'namespace': 'system'}),
                content_type='application/json', headers=headers)

        self.assertEqual(
            [(validation.BODY_PATH_COLLISION, 'namespace')],
            [(f.reason, f.parameter) for f in findings])
        self.assertEqual(400, response.status_code)
        self.assertNotEqual(clean.get_data(), response.get_data())
        self.assertNoInterpreterText(response)

    def test_a_request_with_no_findings_is_untouched(self):
        """The other half of the promise: enforcement must be invisible
        to a well formed request.

        Byte for byte against the same request with the layer switched
        off, so this cannot pass by the layer having quietly rewritten
        every response in some harmless-looking way.
        """
        headers = {'Authorization': self.token}

        findings, patcher = self._spy_on_check()
        with patcher:
            enforced = self.client.get('/auth/namespaces/system',
                                       headers=headers)

        self.assertEqual([], findings)
        self.assertEqual(200, enforced.status_code)

        config.API_VALIDATION_MODE = 'off'
        unvalidated = self.client.get('/auth/namespaces/system',
                                      headers=headers)

        self.assertEqual(unvalidated.status_code, enforced.status_code)
        self.assertEqual(unvalidated.get_data(), enforced.get_data())

    def test_a_raw_body_endpoint_is_not_validated(self):
        """The upload path must stay out of the validator's way.

        A raw body is bytes of arbitrary size and structure, so
        CompiledEndpoint marks the route raw_body and check() skips
        both the unknown-parameter scan and the schema. Nothing pinned
        that under the new default, and enforcement is exactly where
        getting it wrong would break the API's bulk transfer route.

        The 404 is the proof: it comes from arg_is_upload_uuid, which
        is a per-method decorator and therefore only reachable when
        validation has let the request through.

        The body is JSON an ordinary route would refuse outright --
        `banana` is declared nowhere -- and is sent with a JSON content
        type, because bytes which cannot be parsed as a body would make
        this test pass whether the route was skipped or merely
        unparseable. Uploads really do carry arbitrary bytes; what is
        being pinned is that the route is skipped, so the body has to
        be one the scan could otherwise see.
        """
        findings, patcher = self._spy_on_check()

        with patcher, mock.patch(
                'shakenfist.external_api.base.Upload.from_db',
                return_value=None):
            response = self.client.post(
                '/upload/6a9b0f4e-0b2f-4a5e-bd0e-000000000000',
                data=json.dumps({'banana': 'yellow'}),
                content_type='application/json',
                headers={'Authorization': self.token})

        self.assertEqual([], findings)
        self.assertEqual(404, response.status_code, response.get_json())
        self.assertEqual({'error': 'upload not found', 'status': 404},
                         response.get_json())

    def test_more_undeclared_keys_than_the_bound_refuse_a_real_one(self):
        """The overflow finding must never be what a caller is told.

        check() bounds unknown-parameter findings and summarises the
        rest in one '(overflow)' finding. That finding names no
        parameter the caller sent, so if it were ever the first
        enforceable one the refusal would be useless to them.
        """
        body = {'key%03d' % index: 1 for index in
                range(validation.MAX_UNKNOWN_PARAMETER_FINDINGS + 5)}
        findings, patcher = self._spy_on_check()

        with patcher:
            response = self.client.get(
                '/instances', data=json.dumps(body),
                content_type='application/json',
                headers={'Authorization': self.token})

        self.assertEqual(
            validation.MAX_UNKNOWN_PARAMETER_FINDINGS + 1, len(findings))
        self.assertEqual('(overflow)', findings[-1].parameter)
        self.assertEqual(400, response.status_code)
        self.assertEqual(
            {'error': 'key000: not declared by this endpoint', 'status': 400},
            response.get_json())
        self.assertNoInterpreterText(response)

    def test_a_metadata_delete_with_no_body_still_works(self):
        """The five metadata delete handlers lost their `value` kwarg.

        It was accepted and ignored, and UNDECLARED_BY_DESIGN carried
        it until enforcement could refuse it instead. The shipped
        client sends no body at all on a metadata delete, so this is
        that caller.
        """
        response = self.client.delete(
            '/auth/namespaces/system/metadata/foo',
            headers={'Authorization': self.token})

        self.assertEqual(200, response.status_code, response.get_json())

    def test_a_metadata_delete_carrying_a_value_is_refused_by_name(self):
        """And the caller which does send one is told which key it is.

        In 'warn' or 'off' this same request is a TypeError in the
        kwargs merge, because the kwarg is gone from the handler
        whatever the mode -- which the release note states, since it is
        the one thing the rollback does not undo.
        """
        response = self.client.delete(
            '/auth/namespaces/system/metadata/foo',
            data=json.dumps({'value': 'bar'}),
            content_type='application/json',
            headers={'Authorization': self.token})

        self.assertEqual(400, response.status_code)
        self.assertEqual(
            {'error': 'value: not declared by this endpoint', 'status': 400},
            response.get_json())
        self.assertNoInterpreterText(response)

    def test_a_refusal_is_audited_against_the_namespace(self):
        """Enforcement must not cost the namespace its audit trail.

        A refusal is returned from outside every per-method decorator,
        so log_token_use never runs and the namespace would otherwise
        see nothing at all -- an authenticated caller could send
        malformed requests indefinitely and appear in sf-api's log
        alone, which carries neither the key name nor the remote
        address.
        """
        events = []
        with mock.patch('shakenfist.eventlog.add_event',
                        side_effect=lambda event_type, object_type, object_uuid,
                        message, duration=None, extra=None, **kwargs:
                        events.append((message, extra or {}))):
            response = self.client.get(
                '/instances',
                data=json.dumps({'banana': 'yellow'}),
                content_type='application/json',
                headers={'Authorization': self.token})

        self.assertEqual(400, response.status_code)
        refusals = [extra for message, extra in events
                    if message == 'request refused by input validation']
        self.assertEqual(1, len(refusals), events)
        self.assertEqual('key1', refusals[0]['keyname'])
        self.assertEqual('GET', refusals[0]['method'])
        self.assertEqual('/instances', refusals[0]['path'])
        self.assertEqual(validation.UNKNOWN_PARAMETER,
                         refusals[0]['validation-reason'])
        self.assertEqual('banana', refusals[0]['validation-parameter'])
        # And the credential itself is not in the event, in any field.
        self.assertNotIn(self.token, json.dumps(refusals[0]))

    def test_a_refusal_on_a_credential_route_redacts_the_parameter(self):
        """The audit event obeys the same redaction the log does.

        A parameter name is client supplied, so a buggy caller can put
        secret-bearing material in a key position -- which is why
        log_validation_findings replaces it on /auth routes. A
        namespace event is readable by anyone who can read the
        namespace, so a second record of the same refusal must not be
        the one that says it.
        """
        events = []
        with mock.patch('shakenfist.eventlog.add_event',
                        side_effect=lambda event_type, object_type, object_uuid,
                        message, duration=None, extra=None, **kwargs:
                        events.append((message, extra or {}))):
            response = self.client.post(
                '/auth/namespaces/system/keys',
                data=json.dumps({'sekrit-looking-key-name': 'x'}),
                content_type='application/json',
                headers={'Authorization': self.token})

        self.assertEqual(400, response.status_code)
        refusals = [extra for message, extra in events
                    if message == 'request refused by input validation']
        self.assertEqual(1, len(refusals), events)
        self.assertEqual(api_base.REDACTED_PARAMETER,
                         refusals[0]['validation-parameter'])
        self.assertNotIn('sekrit-looking-key-name', json.dumps(refusals[0]))
        # The reason survives, which is what an audit reader needs.
        self.assertEqual(validation.UNKNOWN_PARAMETER,
                         refusals[0]['validation-reason'])

    def test_a_refusal_of_an_unauthenticated_request_is_still_a_refusal(self):
        """The audit event has no token to attribute a @public
        endpoint's refusal to, and must not turn the 400 into anything
        else while discovering that."""
        events = []
        with mock.patch('shakenfist.eventlog.add_event',
                        side_effect=lambda *args, **kwargs:
                        events.append(args[3])):
            response = self.client.post(
                '/auth',
                data=json.dumps({'namespace': 'system', 'key': 'key1',
                                 'banana': 'yellow'}),
                content_type='application/json')

        self.assertEqual(400, response.status_code)
        self.assertEqual(
            {'error': 'banana: not declared by this endpoint', 'status': 400},
            response.get_json())
        self.assertNotIn('request refused by input validation', events)


# Enough of a body to reach placement, so a test about one value fails
# for the reason it says it does. A single node cluster with no
# hypervisor cannot place an instance, so a well formed request lands
# on the scheduler's 507 -- which is the control this file uses to say
# "the request got past every guard", the same one test_required_sweep.py
# and test_instance_create_validation.py use.
PLACEABLE_INSTANCE = {
    'name': 'validationfixture',
    'cpus': 1,
    'memory': 1024,
    'disk': [{'size': 8}]
}


class InstanceCreateBodyTestCase(AuthenticatedStackTestCase):
    """POST /instances at 'enforce', for how its body's integers and dicts compile.

    Through the whole decorator stack for the reason
    AuthenticatedStackTestCase documents, and with record_exception
    spied on rather than performed: a 500 here writes a file under
    /srv/shakenfist/exceptions/ for what is a caller's mistake, and "no
    record was written" is the half that a status code assertion alone
    would not catch.
    """

    mode = 'enforce'

    def _post(self, body):
        # InstancesEndpoint.post caches its Scheduler in a module
        # global and only builds one if that global is falsy, so a
        # request which reaches placement leaves a real Scheduler
        # behind for every later test in the same worker process.
        # patch.object restores the attribute it saved even though the
        # handler reassigns it, which is the containment wanted here;
        # copied from test_instance_create_validation.py, where the
        # same escape produced a 507 in unrelated tests.
        with mock.patch.object(instance_api, 'SCHEDULER', None), \
                mock.patch.object(
                    api_base.util_exceptions, 'record_exception',
                    return_value={'exception-record': 'test'}) as recorded:
            response = self.client.post(
                '/instances', data=json.dumps(body),
                content_type='application/json',
                headers={'Authorization': self.token})
        return response, recorded

    def test_a_fractional_cpu_count_is_a_bad_request(self):
        """A fractional integer, end to end.

        Before an integer field learned to refuse a fractional number
        this answered 500: marshmallow's fields.Integer accepted 1.5
        because int(1.5) succeeds, the check-only layer handed the
        handler the body it was sent, and InstanceData raised a
        pydantic ValidationError. A recorded 500 for a caller's
        mistake, which is what the validation layer exists to stop.
        """
        body = dict(PLACEABLE_INSTANCE)
        body['cpus'] = 1.5
        response, recorded = self._post(body)

        self.assertEqual(400, response.status_code, response.get_json())
        self.assertEqual(
            {'error': 'cpus: Not a valid integer.', 'status': 400},
            response.get_json())
        recorded.assert_not_called()

    def test_a_whole_cpu_count_still_reaches_placement(self):
        """The control. Without it the refusal above could be an
        endpoint which had stopped accepting any cpu count at all."""
        response, recorded = self._post(dict(PLACEABLE_INSTANCE))

        self.assertEqual(507, response.status_code, response.get_json())
        recorded.assert_not_called()

    def test_a_numeric_string_cpu_count_still_reaches_placement(self):
        """The width strict=True could not have, written as an assertion.

        marshmallow's strict=True refuses anything that is not already a
        Python int. `{"cpus": "2"}` is accepted today -- pydantic's lax
        mode converts it -- so refusing it here would be a validator
        narrower than its handler, which is the breaking change dressed
        as a correctness fix that the rule against such validators
        exists to stop. See _ExactInteger's docstring for
        the other half of the argument, which is that strict=True also
        refuses every integer *query* parameter, all of which arrive as
        strings.
        """
        body = dict(PLACEABLE_INSTANCE)
        body['cpus'] = '2'
        response, recorded = self._post(body)

        self.assertEqual(507, response.status_code, response.get_json())
        recorded.assert_not_called()

    def test_metadata_takes_a_dict_and_a_list_under_the_same_key(self):
        """Definition-of-done item 1, and the regression guard for
        metadata publishing no element schema.

        ARGTYPES['dict'] renders a bare {'type': 'object'}, which the
        compiler must keep compiling to fields.Dict rather than to an
        empty nested schema -- marshmallow's default for a schema is
        unknown=RAISE, so an object branch keyed on the type rather
        than on the presence of `properties` would have refused every
        metadata key ever sent. The two shapes here are the ones
        ARGTYPES['dict']'s own comment records sfcbr's k3s traffic
        storing under one parameter.
        """
        for value in ({'a': 'dict'}, ['a', 'list']):
            with self.subTest(value=value):
                body = dict(PLACEABLE_INSTANCE)
                body['metadata'] = {'k3s': value}
                response, recorded = self._post(body)

                self.assertEqual(
                    507, response.status_code, response.get_json())
                recorded.assert_not_called()
