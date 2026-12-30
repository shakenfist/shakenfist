# Copyright 2019 Michael Still and contributors

"""The compilation of declarations into request schemas.

These assertions are about whether the compiled schemas *describe* what
the declarations say -- the property enforcement turns into rejections,
so a mistake caught here is caught before it refuses a caller.
"""

import copy
from unittest import mock

import marshmallow
from marshmallow import fields

from shakenfist import exceptions
from shakenfist import instance as sf_instance
from shakenfist.config import config
from shakenfist.external_api import app as external_api
from shakenfist.external_api import base as api_base
from shakenfist.external_api import declarations
from shakenfist.external_api import validation
from shakenfist.tests import base
from shakenfist.tests.external_api.test_parameter_declarations import (
    ANY_TOKEN_DECLARATIONS, UNDOCUMENTED_BY_DESIGN)

# The fourteen metadata endpoints, without the (always 'value')
# parameter name ANY_TOKEN_DECLARATIONS also carries -- this module
# indexes the compiled registry by (cls, method) alone.
ANY_TOKEN_ENDPOINTS = sorted({(cls, method)
                             for (cls, method, _) in ANY_TOKEN_DECLARATIONS})


def _every_compiled_field(field):
    """A compiled field and everything nested inside it.

    A property of "every compiled field" has to be asserted at every
    depth or it is a property of the top level wearing a broader name,
    and the compiler has two ways down: a list's `inner` and a nested
    schema's `fields`. A diskspec's `size` and a videospec's `memory`
    are nested integers which
    test_every_compiled_integer_refuses_a_fractional_number() below
    would otherwise miss.
    """
    yield field
    inner = getattr(field, 'inner', None)
    if inner is not None:
        yield from _every_compiled_field(inner)
    if isinstance(field, fields.Nested):
        for nested in field.schema.fields.values():
            yield from _every_compiled_field(nested)


class ValidationCompilerTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.saved_node_uuid = config.NODE_UUID
        config.NODE_UUID = 'test-node-uuid'
        self.addCleanup(self._restore_node_uuid)
        self.registry = validation.build_registry(external_api.app)

    def _restore_node_uuid(self):
        config.NODE_UUID = self.saved_node_uuid

    def test_every_documented_handler_compiles(self):
        """A mounted handler resolves to a schema, or is exempt by name.

        The absence of a schema and the presence of an empty one are
        different things, and only one of them is allowed to be silent.
        Without this, a route mounted without a declaration would simply
        not be validated -- absence indistinguishable from success,
        which is the rule the audit was rewritten around.
        """
        mounted = set()
        for view in external_api.app.view_functions.values():
            cls = getattr(view, 'view_class', None)
            if cls is None or not issubclass(cls, api_base.Resource):
                continue
            for method in ('get', 'post', 'put', 'delete', 'patch'):
                if getattr(cls, method, None) is not None:
                    mounted.add((cls.__name__, method))

        uncompiled = mounted - set(self.registry)
        self.assertEqual(
            UNDOCUMENTED_BY_DESIGN, uncompiled,
            'every mounted handler must compile to a schema or be listed '
            'in UNDOCUMENTED_BY_DESIGN. Uncompiled and unlisted: %s'
            % sorted(uncompiled - UNDOCUMENTED_BY_DESIGN))

    def test_compiled_names_match_the_declared_names(self):
        """The runtime compilation agrees with the static audit.

        Two independent readings of the same declarations: this one
        through swagger_helper() and flasgger at import time, the other
        by parsing the source. They are the inputs to enforcement and
        to the fixer respectively, so a disagreement between them is a
        parameter which is validated but not audited, or audited but not
        validated.
        """
        for path, tree, cls, fn in declarations.handlers():
            key = (cls.name, fn.name)
            if key not in self.registry:
                continue
            declared = {d.name for d in declarations.declarations(fn)}
            # The raw body marker names the whole body rather than a
            # parameter within it, and compiles to a flag. Discarded
            # only where the compiler actually treated it as one:
            # RAW_BODY_PARAMETER is the literal string 'body', so an
            # unconditional discard would also hide an ordinary
            # parameter of that name failing to compile.
            if self.registry[key].raw_body:
                declared.discard(api_base.RAW_BODY_PARAMETER)

            self.assertEqual(
                declared, self.registry[key].names,
                '%s.%s: the compiled parameter names differ from the '
                'declared ones' % key)

    def test_the_raw_body_is_not_compiled_as_json(self):
        """An upload body is bytes. Parsing it as JSON would reject
        every upload under enforcement."""
        compiled = self.registry[('UploadDataEndpoint', 'post')]

        self.assertTrue(compiled.raw_body)
        self.assertIsNone(compiled.body)

    def test_only_published_bounds_and_formats_become_validators(self):
        """A validator exists exactly where the specification says one should.

        This test once asserted the opposite for `format`: every
        semantic token rendered a format string and compiled to a bare
        fields.String, which is the reason issue 3269 survived four
        years. Five of those format strings now have a validator apiece,
        so the rule is that a field carries validators if and only if
        the published schema carries a bound *or* a format `_FORMATS`
        knows.

        Derived from the published specification rather than from a
        list of examples, which would go stale as tokens are retyped.
        """
        # netblock still has no pattern -- publishing an IPv4 CIDR
        # regex would describe the API as narrower than
        # NetworksEndpoint.post() is, since it parses with
        # ipaddress.ip_network() and takes IPv6 too. What it has
        # instead is a validator which calls that same function.
        netblock = self.registry[('NetworksEndpoint', 'post')].body
        self.assertIsInstance(netblock.fields['netblock'], fields.String)
        self.assertNotIn(
            'pattern',
            api_base.ARGTYPES['netblock'],
            'netblock must stay pattern-free; see the comment on it in '
            'base.py')
        self.assertEqual(
            [validation._format_netblock],
            list(netblock.fields['netblock'].validators))

        constrained = 0
        formatted = 0
        format_sites = []
        for view in external_api.app.view_functions.values():
            cls = getattr(view, 'view_class', None)
            if cls is None or not issubclass(cls, api_base.Resource):
                continue
            for method in ('get', 'post', 'put', 'delete', 'patch'):
                handler = getattr(cls, method, None)
                specs = getattr(handler, 'specs_dict', None)
                if specs is None:
                    continue
                compiled = self.registry[(cls.__name__, method)]
                for parameter in specs['parameters']:
                    if parameter.get('in') == 'body':
                        published = parameter.get(
                            'schema', {}).get('properties', {})
                        schema = compiled.body
                    elif parameter.get('in') == 'query':
                        published = {parameter['name']: parameter}
                        schema = compiled.query
                    else:
                        continue
                    for name, spec in published.items():
                        bounded = any(k in spec for k in
                                      ('minimum', 'maximum', 'pattern'))
                        semantic = (spec.get('type') == 'string'
                                    and spec.get('format')
                                    in validation._FORMATS)
                        constrained += bool(bounded)
                        formatted += bool(semantic)
                        if semantic:
                            format_sites.append(
                                (cls.__name__, method, name,
                                 spec.get('format')))
                        self.assertEqual(
                            bounded or semantic,
                            bool(schema.fields[name].validators),
                            '%s.%s %s: published bound %s, published '
                            'format %s, compiled validators %s'
                            % (cls.__name__, method, name, bounded,
                               spec.get('format'),
                               schema.fields[name].validators))

        # The rule above is vacuous if nothing is bounded, so the count
        # is pinned. Thirty-two, from two sources which both have to
        # work: nineteen carrying an explicit constraints element (the
        # seven events `limit` caps, the two `key_ttl` ranges, the two
        # namespace claim `expires_in_seconds` minimums, the five
        # agent operation timing parameters -- `deadline_seconds` on
        # all three creating endpoints plus `progress_timeout_seconds`
        # on get and put, the namespace-create name pattern of
        # issue #4250, the admin claims listing's coverage_state
        # pattern, and the console keystroke `hold_ms` range, whose
        # handler clamps as well so the bound holds at every
        # validation mode), and thirteen whose bound comes from the type
        # token alone -- `minimum: 0` rendered by `unsignedinteger` on
        # max_versions, offset, blob limit, cpus, memory and the six
        # namespace claim limits. A change in either is meant to fail
        # here and be re-counted deliberately.
        #
        # Seven events endpoints rather than the original five, because
        # namespaces and namespace claims have events endpoints too.
        #
        # The agent timing five are worth a note: their `minimum: 0` is
        # backed by a 400 in api_base.agent_operation_timing() rather
        # than by the coercion the events `limit` cap uses, so the
        # published bound is honest whatever API_VALIDATION_MODE is set
        # to. They compile into validators here as well, which is
        # belt and braces rather than the mechanism.
        self.assertEqual(32, constrained)

        # And the fourteen semantic format declarations, named rather
        # than merely counted: this is the table each validator's width
        # was established against. A new one
        # arriving here has not had that reading done for it, so it
        # fails until someone does it and adds the row.
        #
        # The instance create's `hold` is the fourteenth, and the
        # reading for it is that a shape hold has no name: it is
        # addressed by uuid and by nothing else, so a value which does
        # not parse as one cannot name a hold at all. The format is
        # therefore exactly as wide as the handler, which answers a
        # reference it cannot resolve -- malformed included -- as a hold
        # that was not found.
        self.assertEqual(
            [
                ('ArtifactUploadEndpoint', 'post', 'blob_uuid', 'uuid'),
                ('ArtifactUploadEndpoint', 'post', 'source_url', 'url'),
                ('ArtifactUploadEndpoint', 'post', 'upload_uuid', 'uuid'),
                ('ArtifactsEndpoint', 'post', 'url', 'url'),
                ('AuthIssuerEndpoint', 'put', 'jwks_uri', 'url'),
                ('AuthIssuersEndpoint', 'post', 'jwks_uri', 'url'),
                ('ClusterOperationsEndpoint', 'get', 'target_uuid', 'uuid'),
                ('InstanceAgentPutEndpoint', 'post', 'blob_uuid', 'uuid'),
                ('InstancesEndpoint', 'post', 'hold', 'uuid'),
                ('InstancesEndpoint', 'post', 'nvram_template', 'url'),
                ('InstancesEndpoint', 'post', 'user_data', 'byte'),
                ('LabelEndpoint', 'post', 'blob_uuid', 'uuid'),
                ('NetworkDNSAddressEndpoint', 'post', 'value',
                 'an IPv4 address as a string'),
                ('NetworksEndpoint', 'post', 'netblock',
                 'a CIDR netblock'),
            ],
            sorted(format_sites))
        self.assertEqual(14, formatted)

    def test_the_prose_formats_still_validate_nothing(self):
        """The tokens step 4 deliberately left alone.

        `namespace` and `node` resolve against the database in a ref
        decorator which answers 404, which is a stronger check than a
        format one and already runs; `uuidorname` is ambiguous by
        construction. Adding any of them to `_FORMATS` would be a
        narrowing, so their absence is asserted rather than assumed.
        """
        for token in ('namespace', 'node', 'uuidorname', 'string',
                      'bearer', 'binary'):
            self.assertNotIn(
                api_base.ARGTYPES[token].get('format'), validation._FORMATS,
                '%s is a prose format and must not compile to a '
                'validator' % token)

        # macaddr is the other deliberate absence, and for the opposite
        # reason: it is already validated, by the anchored pattern
        # ARGTYPES gives it. A _FORMATS entry would be a second
        # definition of one format.
        self.assertIn('pattern', api_base.ARGTYPES['macaddr'])
        self.assertNotIn(
            api_base.ARGTYPES['macaddr']['format'], validation._FORMATS)

    def test_published_bounds_compile_into_validators(self):
        """The other direction: a bound which *is* declared must arrive.

        These bounds are published in the specification so callers can
        see them. If they did not compile, enforcement would apply a
        contract looser than the one the API publishes.
        """
        limit = self.registry[('BlobEventsEndpoint', 'get')].body.fields['limit']
        ranges = [v for v in limit.validators
                  if isinstance(v, marshmallow.validate.Range)]

        self.assertEqual(1, len(ranges))
        self.assertEqual(1, ranges[0].min)
        self.assertEqual(1000, ranges[0].max)

    def test_required_is_recorded_but_not_enforced(self):
        """`required` is recorded, not compiled into the schema.

        Required-ness travels as ``required_names`` and check() enforces
        it under its own reason code, treating an explicit null as
        missing. A compiled field marked required would report the same
        omission a second time, as a schema error with a different
        message. `mode` on the agent-put endpoint is the example:
        declared required, recorded, and compiled as an optional field.
        """
        compiled = self.registry[('InstanceAgentPutEndpoint', 'post')]

        self.assertIn('mode', compiled.required_names)
        self.assertFalse(compiled.body.fields['mode'].required)

        for key, endpoint in self.registry.items():
            for schema in (endpoint.body, endpoint.query):
                if schema is None:
                    continue
                required = [n for n, f in schema.fields.items() if f.required]
                self.assertEqual(
                    [], required,
                    '%s.%s compiled a required field; required-ness belongs '
                    'in required_names, which check() enforces' % key)

    def test_every_field_accepts_null(self):
        """A JSON null reaches the handler as None today.

        Several handlers treat that as "not supplied". Rejecting it
        would be a rule this module invented rather than one any
        declaration states, and in warn-only it would fill the log with
        findings that are artefacts of the compiler.
        """
        for key, endpoint in self.registry.items():
            for schema in (endpoint.body, endpoint.query):
                if schema is None:
                    continue
                rejects = [n for n, f in schema.fields.items()
                           if not f.allow_none]
                self.assertEqual([], rejects, '%s.%s' % key)

    def test_structured_parameters_compile_to_structures(self):
        """The compiler and the specification pin cannot disagree.

        test_openapi_spec.STRUCTURED_PARAMETERS pins what the published
        specification says about the parameters carrying a structure or
        a bound. This compiles from that same rendered specification, so
        the two agreeing is close to tautological -- which is the point.
        It is asserted anyway because the alternative design, mapping
        the type tokens a second time here, would have made them
        independent and therefore able to drift, and that defect class
        has already been hit twice.
        """
        instance_create = self.registry[('InstancesEndpoint', 'post')].body

        # Still a bare Dict, and now the only object in this body which
        # is: metadata publishes no properties because its keys belong
        # to the caller, and the object branch of _field() is
        # keyed on the presence of `properties` precisely so that this
        # one keeps compiling the way it always did.
        self.assertIsInstance(instance_create.fields['metadata'], fields.Dict)

        # A list of diskspecs and a list of networkspecs, so a List of
        # Nested rather than a List of Dict: the element schema is what
        # checks the inside of each structure.
        self.assertIsInstance(instance_create.fields['disk'], fields.List)
        self.assertIsInstance(
            instance_create.fields['disk'].inner, fields.Nested)
        self.assertIsInstance(instance_create.fields['network'], fields.List)
        self.assertIsInstance(
            instance_create.fields['network'].inner, fields.Nested)

        # One videospec rather than a list of them, so a Nested with no
        # List around it.
        self.assertIsInstance(instance_create.fields['video'], fields.Nested)

        # The interface hotplug endpoint takes a single networkspec,
        # rendered from the same Python constant the array above nests.
        hotplug = self.registry[('InstanceInterfacesEndpoint', 'post')].body
        self.assertIsInstance(hotplug.fields['network'], fields.Nested)

        self.assertIsInstance(instance_create.fields['cpus'], fields.Integer)

    def test_every_compiled_integer_refuses_a_fractional_number(self):
        """No compiled integer accepts a fractional number, over the
        whole registry rather than one field.

        _SCALARS is the only place an integer field is constructed, so
        this is close to tautological today -- which is the point, the
        same argument the test above makes about the structured
        parameters. It is asserted anyway because the rule is a
        property of the published API ("no compiled integer claims 1.5
        is an integer") rather than of one line of the compiler, so a
        future branch of _field() which built an integer some other way
        has to fail here.

        The population is pinned as non-empty for the usual reason: the
        rule is vacuous if nothing compiles to an integer at all.
        """
        integers = []
        for key, endpoint in self.registry.items():
            for schema in (endpoint.body, endpoint.query):
                if schema is None:
                    continue
                for name, field in schema.fields.items():
                    for inner in _every_compiled_field(field):
                        if isinstance(inner, fields.Integer):
                            integers.append(('%s.%s' % key, name, inner))

        self.assertNotEqual([], integers)
        # Asserted by asking the field rather than by checking its
        # class: the class is how it is done today, the refusal is what
        # the rule actually promises.
        accepted = []
        for where, name, field in integers:
            try:
                field.deserialize(1.5)
                accepted.append((where, name))
            except marshmallow.ValidationError:
                pass
        self.assertEqual([], accepted)

    def test_any_accepts_every_json_shape(self):
        """'any' compiles to fields.Raw, the same fallback the compiler
        already uses for a type token it does not recognise -- that path
        drops published bounds, because a Range on a Raw field raises
        TypeError through schema.validate(), so a Raw field carrying none
        is already the supported case. Proved at every one of the
        fourteen metadata `value` sites, not just one, because a future
        compiler change could special-case the token by name and treat
        the others differently."""
        for (cls, method) in ANY_TOKEN_ENDPOINTS:
            value = self.registry[(cls, method)].body.fields['value']
            with self.subTest(cls=cls, method=method):
                self.assertIsInstance(value, fields.Raw)
                self.assertEqual({'a': 1}, value.deserialize({'a': 1}))
                self.assertEqual([1, 2, 3], value.deserialize([1, 2, 3]))
                self.assertEqual('a string', value.deserialize('a string'))
                self.assertIsNone(value.deserialize(None))

    def test_any_is_not_compiled_through_the_unrecognised_type_path(self):
        """'any' is deliberate, so it must not use the fallback.

        Both paths return fields.Raw, so the resulting *field* cannot
        tell them apart -- only the warning can, and the warning is the
        point. The fallback shouts "unrecognised parameter type in the
        published specification", which is a real signal: a token the
        vocabulary defines and the compiler does not is a compiler bug.
        While 'any' took that path, sf-api logged fourteen of those at
        every start and a genuinely unrecognised token was
        indistinguishable from the expected noise.

        Asserted over a whole registry build rather than one call,
        because the property wanted is that a correct tree compiles
        silently -- which also fails the day a real unrecognised token
        arrives, and that is a failure worth having.
        """
        with mock.patch.object(validation, 'LOG') as mock_log:
            validation.build_registry(external_api.app)

        self.assertEqual(
            [], mock_log.with_fields.return_value.warning.call_args_list,
            'compiling the published specification warned. Either a type '
            'token really is unrecognised, or a deliberate one has fallen '
            'back into the unrecognised path the way `any` once did.')

    def test_an_unrecognised_token_still_warns(self):
        """The mutation check on the test above.

        A LOG patched over the whole build would also record nothing if
        the warning had simply been deleted, so this proves the
        fallback is still there and still audible, and that the
        assertion above is looking in the place a warning would land.
        """
        with mock.patch.object(validation, 'LOG') as mock_log:
            field = validation._field({'type': 'widget'})

        self.assertIsInstance(field, fields.Raw)
        self.assertEqual(
            1, mock_log.with_fields.return_value.warning.call_count)

    def test_the_any_rendering_is_the_one_the_vocabulary_publishes(self):
        """The compiler recognises `any` by ARGTYPES' own rendering.

        The recognition is a comparison against a rendered `format`
        string, which is a shape a hand-written duplicate would drift
        from silently -- the compiled schema would then say something
        the published specification does not. base.py builds the token
        from validation.ANY_VALUE_FORMAT for that reason, and this
        holds it there.
        """
        self.assertEqual(
            {'format': validation.ANY_VALUE_FORMAT},
            api_base.ARGTYPES['any'])
        self.assertNotIn('type', api_base.ARGTYPES['any'])

    def test_console_length_keeps_its_sentinel(self):
        """-1 means "the whole log", and the functional suite sends it.

        The regression this guards was shipped once already: retyping
        this to unsignedinteger published minimum 0 over a value
        get_console_data() special-cases. Here it would compile into a
        rejection rather than merely a wrong line of documentation.
        """
        length = self.registry[
            ('InstanceConsoleDataEndpoint', 'get')].body.fields['length']

        self.assertEqual([], list(length.validators))
        self.assertEqual(-1, length.deserialize(-1))


class NestedMessageFlatteningTestCase(base.ShakenFistTestCase):
    """A container's element errors must name the element, not a dict.

    marshmallow answers validate() with a list of strings when a field
    is wrong and a dict keyed by index when a container's *elements*
    are wrong. Under enforcement the finding detail is the caller's
    error message, not just a log line, so rendering that dict with
    str() would answer `disk: {0: ['Not a valid mapping type.']}`.
    """

    class _Schema(marshmallow.Schema):
        disk = fields.List(fields.Dict())
        tags = fields.List(fields.String())
        name = fields.String()
        # A list of structured elements, the shape a diskspec array
        # compiles to, so an error arrives two levels down rather than
        # one.
        spec = fields.List(fields.Nested(
            marshmallow.Schema.from_dict({
                'size': fields.Integer(allow_none=True),
                'base': fields.String(allow_none=True)})(
                    unknown=marshmallow.RAISE),
            allow_none=True), allow_none=True)

    def _findings(self, supplied):
        schema = self._Schema(unknown=marshmallow.EXCLUDE)
        return [(f.parameter, f.detail)
                for f in validation._schema_findings(schema, supplied)]

    def test_a_bad_element_names_its_index(self):
        self.assertEqual(
            [('disk[0]', 'Not a valid mapping type.')],
            self._findings({'disk': ['not a dict']}))

    def test_every_bad_element_is_reported_in_order(self):
        self.assertEqual(
            [('disk[0]', 'Not a valid mapping type.'),
             ('disk[1]', 'Not a valid mapping type.')],
            self._findings({'disk': ['one', 'two']}))

    def test_indices_are_ordered_numerically_not_lexically(self):
        """Eleven elements, because two cannot tell the difference.

        marshmallow keys a sequence error by integer index, and
        sorting those as strings gives 0, 1, 10, 2 -- so a caller whose
        third and eleventh disks are both malformed would be told about
        `disk[10]`, since enforcement answers with the first finding
        only. The count here is deliberately past ten.
        """
        self.assertEqual(
            ['disk[%d]' % index for index in range(12)],
            [parameter for parameter, _ in
             self._findings({'disk': ['x'] * 12})])

    def test_a_nested_failure_names_an_indexed_dotted_path(self):
        """A nested failure names its path, and definition-of-done
        item 6.

        marshmallow reports a failure inside a nested schema as a
        nested dict -- {'spec': {1: {'size': ['Not a valid
        integer.']}}} -- and a finding naming only `spec` would make a
        list of six diskspecs impossible to debug. The recursion which
        produces `disk[0]` for an array element already produces this;
        the second index is deliberate, because a path built from the
        first element only would pass with a hard coded 0.
        """
        self.assertEqual(
            [('spec[1].size', 'Not a valid integer.')],
            self._findings({'spec': [{'size': 8}, {'size': 'eight'}]}))

    def test_an_unknown_nested_key_names_its_path_too(self):
        # unknown=RAISE keys its error by the offending key, so it
        # arrives through the same recursion and must read the same
        # way.
        self.assertEqual(
            [('spec[0].wombat', 'Unknown field.')],
            self._findings({'spec': [{'size': 8, 'wombat': 1}]}))

    def test_a_nested_finding_carries_the_nested_value_type(self):
        # The path _flatten_messages carries is what lets a finding
        # report the type of the value that actually failed rather than
        # the type of the array around it, a finding carrying the type
        # and never the value.
        findings = validation._schema_findings(
            self._Schema(unknown=marshmallow.EXCLUDE),
            {'spec': [{'size': 8}, {'size': ['a', 'list']}]})

        self.assertEqual(
            [('spec[1].size', 'list')],
            [(f.parameter, f.value_type) for f in findings])

    def test_the_findings_one_container_can_produce_are_bounded(self):
        """Nothing bounds a request body, so something must bound this.

        Each finding is a log line shipped to centralised logging, and
        naming elements individually is precisely what turns one bad
        parameter into one line per element. The unknown-parameter scan
        is bounded for the same reason; element naming gave type
        mismatches the same unbounded property.
        """
        findings = self._findings(
            {'disk': ['x'] * (validation.MAX_TYPE_MISMATCH_FINDINGS + 500)})

        self.assertEqual(
            validation.MAX_TYPE_MISMATCH_FINDINGS + 1, len(findings))
        self.assertEqual(
            ('(overflow)',
             '500 further mismatching values not reported individually'),
            findings[-1])
        # The bound is on findings, not on which ones: the reported
        # elements are still the first ones, in order.
        self.assertEqual(
            ['disk[%d]' % index
             for index in range(validation.MAX_TYPE_MISMATCH_FINDINGS)],
            [parameter for parameter, _ in findings[:-1]])

    def test_a_finding_carries_the_element_type_not_the_containers(self):
        """The type is the only thing a finding says about a value, so
        it must be the type of the value that failed.
        `disk[0]` reported as a list describes the array around it."""
        schema = self._Schema(unknown=marshmallow.EXCLUDE)
        findings = validation._schema_findings(
            schema, {'disk': ['a string'], 'tags': [{'a': 1}]})

        self.assertEqual(
            [('disk[0]', 'str'), ('tags[0]', 'dict')],
            sorted((f.parameter, f.value_type) for f in findings))

    def test_an_unresolvable_path_falls_back_to_the_container(self):
        # marshmallow can key an error by something the supplied value
        # has no entry for. The container's type is still true of what
        # the caller sent, which beats reporting nothing.
        self.assertEqual(
            'list',
            validation.Finding(
                validation.TYPE_MISMATCH, 'disk[3]', 'nope',
                validation._element_value(['only one'], (3,))).value_type)

    def test_a_scalar_field_is_unchanged(self):
        # The flattening must not disturb the shape the rest of the
        # phase's tests pin, which is the common case by far.
        self.assertEqual(
            [('name', 'Not a valid string.')], self._findings({'name': 5}))

    def test_a_whole_container_of_the_wrong_type_is_unchanged(self):
        # marshmallow answers a plain list here, not a dict, so this
        # never went through the nested path at all.
        self.assertEqual(
            [('disk', 'Not a valid list.')],
            self._findings({'disk': 'not a list'}))

    def test_no_detail_renders_a_python_repr(self):
        # The property the fix exists for, stated directly: whatever
        # marshmallow nests, no finding may carry a dict or list repr
        # into the caller's error message.
        for supplied in ({'disk': ['x']}, {'tags': [{'a': 1}]},
                         {'disk': ['x', 'y']}, {'name': 5}):
            for parameter, detail in self._findings(supplied):
                self.assertNotIn('{', detail, parameter)
                self.assertNotIn('[', detail, parameter)


# The shape a structured type token renders: a diskspec, near enough.
# Written out here rather than read from ARGTYPES so that these tests
# exercise the compiler independently of the vocabulary. The compiler's
# contract is with the *rendered specification* and not with any type
# token (see validation.py's module docstring), so the fragment a test
# hands it is exactly as good evidence as one ARGTYPES produced.
OBJECT_FRAGMENT = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['size'],
    'properties': {
        'size': {'type': 'integer', 'minimum': 0},
        'base': {'type': 'string'},
        'type': {'type': 'string'},
    },
}


def _permissive_fragment():
    """OBJECT_FRAGMENT with additionalProperties dropped, nothing else."""
    out = dict(OBJECT_FRAGMENT)
    del out['additionalProperties']
    return out


class ObjectFragmentCompilationTestCase(base.ShakenFistTestCase):
    """A rendered `properties` block becomes a nested schema.

    Without this, `_SCALARS` mapped `object` to fields.Dict and nothing
    else, so a diskspec was checked for being a mapping and then handed
    to the handler unexamined -- eleven nested values were a recorded
    500 and nine more were accepted in silence.

    Asserted through _schema_findings() rather than against marshmallow's
    raw error dict, because the finding is what a caller sees: under
    enforcement the detail string is the response body's error message.
    """

    def _findings(self, field, supplied):
        schema = marshmallow.Schema.from_dict({'disk': field})()
        return [(f.parameter, f.detail)
                for f in validation._schema_findings(schema, supplied)]

    def test_a_fragment_with_properties_compiles_to_a_nested_schema(self):
        field = validation._field(OBJECT_FRAGMENT)

        self.assertIsInstance(field, fields.Nested)
        self.assertEqual(
            [('disk.size', 'Not a valid integer.')],
            self._findings(field, {'disk': {'size': 'eight'}}))
        self.assertEqual(
            [], self._findings(
                field, {'disk': {'size': 8, 'base': 'label:ubuntu',
                                 'type': 'disk'}}))

    def test_each_property_compiles_through_the_same_path(self):
        """A property is a rendered fragment like any other, so
        everything _field() knows applies one level down too -- which is
        the whole reason the branch recurses rather than building
        fields.Dict(keys=..., values=...). The published minimum on
        `size` is the visible case."""
        field = validation._field(OBJECT_FRAGMENT)

        self.assertEqual(
            [('disk.size', 'Must be greater than or equal to 0.')],
            self._findings(field, {'disk': {'size': -1}}))
        self.assertEqual(
            [('disk.base', 'Not a valid string.')],
            self._findings(field, {'disk': {'size': 8, 'base': 5}}))

    def test_a_fragment_without_properties_is_still_a_mapping(self):
        """Why the object branch is keyed on `properties` rather than
        on the type being `object`.

        ARGTYPES['dict'] renders a bare {'type': 'object'}, and two live
        parameters need that to keep meaning "any mapping at all":
        `metadata` on POST /instances, whose keys are the caller's, and
        `bound_claims` on the mapping rule endpoints, which
        federation.py guards by hand with better messages than a schema
        could produce. A branch keyed on the type would have compiled
        both to an empty nested schema -- which, with marshmallow's
        default of unknown=RAISE, would have refused every key either
        one has ever carried.
        """
        field = validation._field(api_base.ARGTYPES['dict'])

        self.assertIsInstance(field, fields.Dict)
        self.assertNotIsInstance(field, fields.Nested)
        self.assertEqual(
            [], self._findings(field, {'disk': {'anything': 'at all'}}))

    def test_a_mapping_takes_both_a_dict_and_a_list_as_one_value(self):
        """The shape ARGTYPES['dict']'s own comment records sfcbr's k3s
        traffic storing under one parameter. It is asserted here at the
        compiler, and end to end through POST /instances in
        test_request_validation.MetadataStaysUnconstrainedTestCase --
        the second is the one definition-of-done item 1 asks for, and
        this is the one which says where it broke."""
        field = validation._field(api_base.ARGTYPES['dict'])

        for value in ({'nested': 'dict'}, ['a', 'list'], 'a string', 5):
            with self.subTest(value=value):
                self.assertEqual(
                    [], self._findings(field, {'disk': {'k3s': value}}))

    def test_unknown_keys_are_refused_only_where_the_fragment_says_so(self):
        """additionalProperties: false compiles to unknown=RAISE.

        The EXCLUDE arm is the one worth testing: marshmallow's own
        default for a schema is RAISE, so without writing EXCLUDE out
        every structured token would refuse unknown keys whether it
        published additionalProperties: false or not, and the published
        specification would say something the server does not do.
        """
        refuses = validation._field(OBJECT_FRAGMENT)
        permits = validation._field(_permissive_fragment())

        self.assertEqual(marshmallow.RAISE, refuses.schema.unknown)
        self.assertEqual(
            [('disk.wombat', 'Unknown field.')],
            self._findings(refuses, {'disk': {'size': 8, 'wombat': 1}}))

        self.assertEqual(marshmallow.EXCLUDE, permits.schema.unknown)
        self.assertEqual(
            [], self._findings(permits, {'disk': {'size': 8, 'wombat': 1}}))

    def test_a_required_property_is_honoured(self):
        """A property inside a fragment has no CompiledEndpoint to carry
        its required-ness as metadata the way a parameter does, so
        marshmallow enforces it directly. Still a check and never a
        coercion: the absence becomes a finding naming its path."""
        required = validation._field(OBJECT_FRAGMENT)

        self.assertEqual(
            [('disk.size', 'Missing data for required field.')],
            self._findings(required, {'disk': {'base': 'label:ubuntu'}}))
        # And the properties the fragment does not list stay optional.
        self.assertEqual([], self._findings(required, {'disk': {'size': 8}}))

    def test_an_optional_property_still_accepts_a_null(self):
        """_field()'s nullability rule reaches one level down as well.

        An optional compiled field is allow_none=True because a JSON
        null reaches the handler as None today and several handlers
        read that as "not supplied" -- and the shipped client sends
        five documented keys that way on every instance create. A
        nested field which refused one would be a rule
        this module invented rather than one any declaration states.

        The fragment itself is nullable for the same reason: `disk`
        here is an ordinary optional parameter, and whether a null one
        is refused is check()'s question about compiled.required_names,
        not this field's.
        """
        field = validation._field(OBJECT_FRAGMENT)

        self.assertEqual(
            [], self._findings(field, {'disk': {'size': 8, 'base': None}}))
        self.assertEqual([], self._findings(field, {'disk': None}))

    def test_a_required_property_refuses_a_null(self):
        """A required property refuses an explicit null, not only an omission.

        `required` inside a fragment means present *and not an explicit
        null*, which is the meaning `required` has at the top level:
        check() walks compiled.required_names and treats a null as
        missing, so `POST /instances {"cpus": null}` answers
        `cpus: declared required but not supplied` rather than reaching
        a handler which cannot cope with it. This asserts the same rule
        one level down.

        The two messages are the point. An omission and a null are one
        fact from the handler's side -- it was not given a network --
        so a caller gets one answer for them, not marshmallow's
        `Field may not be null.` for one and `Missing data for required
        field.` for the other.
        """
        field = validation._field(OBJECT_FRAGMENT)

        absent = self._findings(field, {'disk': {'base': 'label:ubuntu'}})
        null = self._findings(field, {'disk': {'size': None}})

        self.assertEqual(
            [('disk.size', 'Missing data for required field.')], null)
        self.assertEqual(absent, null)

    def test_the_two_required_messages_are_the_same_string(self):
        """What keeps the answers above from drifting apart.

        _field() overrides a required field's `null` message with its
        own `required` message rather than writing the text out, so the
        two are the same string by construction. That only holds while
        no marshmallow field class overrides one of them without the
        other, which is a property of a library this module does not
        own -- so it is asserted for every field class the compiler can
        build rather than assumed.
        """
        specs = [{'type': token} for token in sorted(validation._SCALARS)]
        specs.append({'type': 'array', 'items': {'type': 'string'}})
        specs.append(OBJECT_FRAGMENT)
        specs.append({'format': validation.ANY_VALUE_FORMAT})
        specs.append({'type': 'no-such-type'})

        for spec in specs:
            with self.subTest(spec=spec):
                field = validation._field(spec, required=True)
                self.assertFalse(field.allow_none)
                self.assertEqual(field.error_messages['required'],
                                 field.error_messages['null'])

    def test_a_bound_on_the_fragment_itself_is_dropped(self):
        """The same reasoning the `any` and unrecognised-type branches
        record, and the reason this branch pops `validate` too.

        validate.Range meeting a mapping raises TypeError rather than
        ValidationError, which escapes schema.validate() into
        _schema_findings' broad except -- and that reports *no* findings
        for the whole request, silently disabling every other check on
        it. base._validated_constraints() refuses a minimum, maximum or
        pattern on a non-numeric, non-string type at import time, so
        none can arrive here from a declaration today; this is what
        keeps a future token rendering its own from doing the damage.
        """
        bounded = dict(OBJECT_FRAGMENT)
        bounded['minimum'] = 1
        bounded['pattern'] = '^x$'

        field = validation._field(bounded)

        self.assertEqual([], list(field.validators))
        self.assertEqual([], self._findings(field, {'disk': {'size': 8}}))


class ExactIntegerTestCase(base.ShakenFistTestCase):
    """1.5 is not an integer.

    The compiled path is check-only: validate_request()
    runs schema.validate() for its findings and discards the
    deserialised result, so the handler receives the body the caller
    sent. marshmallow's fields.Integer accepts anything int() will take,
    so before this `POST /instances {"cpus": 1.5}` passed validation,
    reached InstanceData unchanged and raised a pydantic
    ValidationError -- a recorded 500 for a caller's mistake.

    What the field must *not* do is refuse a value the server converts
    faithfully today, which is why this is not marshmallow's
    strict=True. See _ExactInteger's docstring, and the two tests below
    which pin the width.
    """

    def _error(self, field, value):
        try:
            field.deserialize(value)
        except marshmallow.ValidationError as e:
            return e.messages
        return None

    def test_a_fractional_number_is_not_an_integer(self):
        field = validation._field({'type': 'integer'})

        self.assertEqual(['Not a valid integer.'], self._error(field, 1.5))
        self.assertEqual(['Not a valid integer.'], self._error(field, -0.5))

    def test_an_integral_float_is_an_integer(self):
        """JSON has one numeric type, so 8.0 and 8 are the same JSON
        number and reading the first as the integer 8 invents nothing.
        It is also accepted today, and a validator must be no narrower
        than its handler."""
        field = validation._field({'type': 'integer'})

        self.assertEqual(8, field.deserialize(8.0))
        self.assertEqual(8, field.deserialize(8))

    def test_a_numeric_string_is_still_an_integer(self):
        """The reason strict=True cannot be used, and it is not a
        nicety: base.py hands flask.request.args.to_dict() to check(),
        so every integer *query* parameter arrives as a string.
        `offset=10` on GET /blobs/<uuid>/data is the live case, and
        strict=True answered `400 offset: Not a valid integer.` for
        it."""
        field = validation._field({'type': 'integer'})

        self.assertEqual(10, field.deserialize('10'))
        self.assertEqual(-1, field.deserialize('-1'))
        # A fractional string was already refused, by int() itself.
        self.assertEqual(['Not a valid integer.'], self._error(field, '1.5'))

    def test_a_number_field_is_left_alone(self):
        """fields.Float has the same flag and must not get it. JSON has
        one numeric type and every integer is a valid float, so a
        `number` field accepting an integer is describing JSON rather
        than lying about it."""
        field = validation._field({'type': 'number'})

        self.assertIsInstance(field, fields.Float)
        self.assertEqual(2.0, field.deserialize(2))
        self.assertEqual(1.5, field.deserialize(1.5))

    def test_the_check_reaches_every_nesting_depth(self):
        """Fractional numbers are refused at every nesting depth, and a
        nested integer such as a diskspec's `size` is the case that would
        otherwise inherit the lie."""
        field = validation._field(
            {'type': 'array', 'items': OBJECT_FRAGMENT})
        schema = marshmallow.Schema.from_dict({'disk': field})()

        self.assertEqual(
            [('disk[1].size', 'Not a valid integer.')],
            [(f.parameter, f.detail) for f in validation._schema_findings(
                schema, {'disk': [{'size': 8}, {'size': 8.5}]})])


def _rendered(token):
    """ARGTYPES[token] as a declaration renders it.

    The deep copy is not ceremony. swagger_helper() makes exactly this
    copy before merging a declaration's constraints, and the comment
    there says why, so a test which compiled the module level constant
    directly would be compiling an object no request ever meets.
    """
    return copy.deepcopy(api_base.ARGTYPES[token])


class StructuredTokenCompilationTestCase(base.ShakenFistTestCase):
    """What the three structured specs really accept, compiled not read.

    ARGTYPES renders them through five tokens: diskspec,
    arrayofdiskspec, networkspec, arrayofnetworkspec and videospec. This
    module's standing rule is that the published document and the
    enforced check are the same structure by construction, so the way to
    find out what one of those tokens says is to compile the fragment it
    renders and send values through it. A test which read the constant and asserted
    its keys would only be asserting that the literal is the literal.

    Every assertion is against _schema_findings() rather than against
    marshmallow's raw error dict, because the finding is what a caller
    sees: under enforcement the detail string is the response body's
    error message.

    The tokens are compiled straight from ARGTYPES, not through any
    declaration that carries them.
    """

    def _findings(self, token, supplied):
        field = validation._field(_rendered(token))
        schema = marshmallow.Schema.from_dict({'spec': field})()
        return [(f.parameter, f.detail) for f in
                validation._schema_findings(schema, {'spec': supplied})]

    # --- diskspec ------------------------------------------------------

    def test_a_complete_diskspec_is_accepted(self):
        self.assertEqual([], self._findings('diskspec', {
            'size': 20, 'base': 'debian:11', 'bus': 'virtio',
            'type': 'disk'}))
        # And every value of the enums, because an enum with a typo in
        # it refuses a value the server takes and nothing else would
        # notice.
        for bus in ('sata', 'scsi', 'usb', 'virtio', 'nvme'):
            self.assertEqual([], self._findings('diskspec', {'bus': bus}), bus)
        for kind in ('disk', 'cdrom'):
            self.assertEqual(
                [], self._findings('diskspec', {'type': kind}), kind)

    def test_the_diskspec_a_shipped_client_actually_sends(self):
        """What a shipped client sends, asserted rather than trusted.

        The CLI's `-d` sends bus and type as an explicit JSON null on
        every call (commandline/instance.py:454) and the ansible
        collection's `diskspecs:` path sends a null size as well
        (sf_instance.py:398). A schema which refused any of those would
        break the shipped clients on a normal, working request, so it is
        worth an assertion rather than a comment. The sizeless cdrom is
        test_ci_capacity_wait.py:242's, and means "the size of the base
        image".
        """
        self.assertEqual([], self._findings('diskspec', {
            'size': 20, 'base': 'debian:11', 'bus': None, 'type': None}))
        self.assertEqual([], self._findings('diskspec', {
            'size': None, 'base': None, 'bus': None, 'type': 'disk'}))
        self.assertEqual([], self._findings('diskspec', {
            'base': 'sf://upload/system/123', 'type': 'cdrom'}))
        self.assertEqual([], self._findings('diskspec', {}))
        # And zero, which is why the bound is minimum 0 rather than
        # the tidier looking 1: every consumer of a disk size skips a
        # falsy one, so 0 means what the documented null means.
        self.assertEqual([], self._findings('diskspec', {
            'size': 0, 'base': 'debian:11'}))

    def test_each_diskspec_key_refuses_its_own_bad_value(self):
        for (supplied, expected) in [
                # A non-numeric size reaches int() in
                # instance._safe_int_cast and scheduler.py and is a
                # recorded 500 today.
                ({'size': 'banana'}, ('spec.size', 'Not a valid integer.')),
                ({'size': 8.5}, ('spec.size', 'Not a valid integer.')),
                # The reason for that bound: a negative size
                # corrupts the capacity ledger rather than failing
                # anything.
                ({'size': -5},
                 ('spec.size', 'Must be greater than or equal to 0.')),
                # A non-string base is an AttributeError in
                # util_general.noneish.
                ({'base': 5}, ('spec.base', 'Not a valid string.')),
                ({'bus': 'banana'},
                 ('spec.bus',
                  'Must be one of: sata, scsi, usb, virtio, nvme.')),
                # Removed in v0.7, and refused by the handler's bus
                # check like any other unknown bus (its IDE-specific
                # guard was dead code and has been deleted).
                ({'bus': 'ide'},
                 ('spec.bus',
                  'Must be one of: sata, scsi, usb, virtio, nvme.')),
                # A deliberate narrowing: floppy is a real libvirt
                # device name and is treated as a plain disk by every
                # code path we own.
                ({'type': 'floppy'},
                 ('spec.type', 'Must be one of: disk, cdrom.')),
                ({'type': 5}, ('spec.type', 'Not a valid string.'))]:
            with self.subTest(supplied=supplied):
                self.assertEqual(
                    [expected], self._findings('diskspec', supplied))

    def test_an_unknown_diskspec_key_is_refused(self):
        """An unknown key is refused, which is the original complaint
        of issue #936: `-D siz=20` produced a default sized disk and
        told the caller nothing."""
        self.assertEqual(
            [('spec.siz', 'Unknown field.')],
            self._findings('diskspec', {'siz': 20}))

    def test_a_bad_diskspec_names_its_index(self):
        """A nested failure names its path. A list of six diskspecs
        with one bad size is unusable to debug if the finding names
        only `disk`."""
        field = validation._field(_rendered('arrayofdiskspec'))
        schema = marshmallow.Schema.from_dict({'disk': field})()

        self.assertEqual(
            [('disk[1].size', 'Not a valid integer.')],
            [(f.parameter, f.detail) for f in validation._schema_findings(
                schema, {'disk': [{'size': 20}, {'size': 'banana'}]})])

    def test_a_caller_key_named_schema_keeps_its_name(self):
        """`_schema` is marshmallow's sentinel *and* a legal JSON key.

        The flattener collapses the sentinel onto the container's own
        name, because `disk[0]._schema: Invalid input type.` would send
        a caller looking for a field of that name which the
        specification does not publish. A caller who actually sends a
        key called `_schema` must keep it, in the one place this phase
        exists to make legible -- so the two are discriminated on
        whether the element is a mapping, which is the only state in
        which the sentinel is reachable, rather than on the key alone.
        """
        field = validation._field(_rendered('arrayofdiskspec'))
        schema = marshmallow.Schema.from_dict({'disk': field})()

        def findings(body):
            return [(f.parameter, f.detail)
                    for f in validation._schema_findings(schema, body)]

        self.assertEqual(
            [('disk[0]._schema', 'Unknown field.')],
            findings({'disk': [{'size': 20, '_schema': 1}]}))

        # The sentinel, unchanged: the element is not a mapping, so the
        # failure is about disk[0] and says so.
        self.assertEqual(
            [('disk[0]', 'Not a valid mapping type.')],
            findings({'disk': ['nope']}))

    # --- networkspec ---------------------------------------------------

    def test_a_complete_networkspec_is_accepted(self):
        self.assertEqual([], self._findings('networkspec', {
            'network_uuid': 'dbe5bd2c-4b5b-4e2a-a6a5-8a3f1f2b0d8e',
            'macaddress': '02:00:00:ea:3a:28', 'address': '10.0.0.5',
            'model': 'virtio', 'float': True}))

    def test_a_network_may_be_named_rather_than_uuided(self):
        """Why the fragment publishes no `uuid` format.

        usage.md:255 documents naming a network and
        cluster_ci_tests/test_networking.py sends 'barry_net'; the value
        goes to Network.from_db_by_ref, which resolves either. A format
        here would answer 400 to a documented, tested request.
        """
        self.assertEqual([], self._findings(
            'networkspec', {'network_uuid': 'barry_net'}))

    def test_the_networkspec_a_shipped_client_actually_sends(self):
        """What a shipped client sends again, and here it is not an
        edge case: the CLI sends `'macaddress': None` on *every* create
        and every add-interface (commandline/instance.py:473 and :998), and
        guest_ci_tests/test_cloudinit.py:85 sends an explicit null
        address. The pattern on macaddress does not fire on a null
        because marshmallow runs no validator on one."""
        self.assertEqual([], self._findings('networkspec', {
            'network_uuid': 'barry_net', 'macaddress': None,
            'address': None, 'model': 'virtio', 'float': False}))

    def test_the_literal_string_none_is_an_address(self):
        """usage.md:281 documents it, meaning "this interface has no
        address", and external_api/instance.py:401 reads it through
        util_general.noneish. It is why `address` is not typed ipv4,
        whose format compiles to a real ipaddress check."""
        self.assertEqual([], self._findings('networkspec', {
            'network_uuid': 'barry_net', 'address': 'none'}))

    def test_any_nic_model_is_accepted(self):
        """No enum, which the census corrected: one is published only
        where the server refuses a value outside it.

        network[].model is rendered into the domain XML at
        libvirt.tmpl:139, so the set which works is the hypervisor's
        qemu build. Our own two documentation pages disagree about it:
        usage.md:288 recommends ne2k_isa and
        api_reference/instances.md:105 omits it. An enum taken from
        either would answer 400 to a value the user guide tells people
        to use. The pattern issue #4242 added is not an enum in
        disguise: every name qemu could ever use fits it, which is what
        the fourth, invented model below is in this list to show.
        """
        self.assertNotIn(
            'enum',
            api_base.ARGTYPES['networkspec']['properties']['model'])
        for model in ('virtio', 'e1000', 'ne2k_isa', 'something-qemu-added'):
            with self.subTest(model=model):
                self.assertEqual([], self._findings('networkspec', {
                    'network_uuid': 'barry_net', 'model': model}))

    def test_a_model_which_could_close_its_attribute_is_refused(self):
        """Issue #4242: both model values are interpolated into quoted
        attributes of the libvirt domain XML, so a value carrying an
        XML metacharacter could close the attribute and write further
        device elements into the domain definition. The published
        pattern refuses every such value at enforce; the render-time
        escaping in instance._xml_attribute_escape() is the guard which
        holds when API_VALIDATION_MODE rolls this schema back. Both
        fragments are asserted to carry the *same* pattern constant, so
        the two cannot drift apart.
        """
        for token in ('networkspec', 'videospec'):
            self.assertEqual(
                api_base.DEVICE_MODEL_PATTERN,
                api_base.ARGTYPES[token]['properties']['model']['pattern'])

        for hostile in ("virtio'/><x", 'cirrus"/><x', 'a&b', 'x' * 33, ''):
            with self.subTest(hostile=hostile):
                self.assertEqual(
                    [('spec.model',
                      'String does not match expected pattern.')],
                    self._findings('networkspec', {
                        'network_uuid': 'barry_net', 'model': hostile}))
                self.assertEqual(
                    [('spec.model',
                      'String does not match expected pattern.')],
                    self._findings('videospec', {'model': hostile}))

    def test_each_networkspec_key_refuses_its_own_bad_value(self):
        for (supplied, expected) in [
                # A non-string network_uuid is an AttributeError in
                # util_network.valid_uuid4.
                ({'network_uuid': 5},
                 ('spec.network_uuid', 'Not a valid string.')),
                ({'network_uuid': {'name': 'barry_net'}},
                 ('spec.network_uuid', 'Not a valid string.')),
                ({'network_uuid': 'barry_net', 'macaddress': 'banana'},
                 ('spec.macaddress',
                  'String does not match expected pattern.')),
                # A non-string address is an AttributeError in
                # util_general.noneish, from
                # external_api/instance.py:369.
                ({'network_uuid': 'barry_net', 'address': 5},
                 ('spec.address', 'Not a valid string.')),
                # A non-string model is pydantic, building the
                # NetworkInterface.
                ({'network_uuid': 'barry_net', 'model': 5},
                 ('spec.model', 'Not a valid string.'))]:
            with self.subTest(supplied=supplied):
                self.assertEqual(
                    [expected], self._findings('networkspec', supplied))

    def test_a_netdesc_without_a_network_is_refused(self):
        """_netdesc_safety_checks already refuses this, so the fragment
        publishes a refusal the server makes rather than inventing
        one -- and the handler's own check stays, because warn and off
        must not hand back a newly unguarded API."""
        self.assertEqual(
            [('spec.network_uuid', 'Missing data for required field.')],
            self._findings('networkspec', {'macaddress': None}))

    def test_a_null_network_uuid_is_refused_by_the_schema(self):
        """The half of the netdesc rule step 3 found unbuilt and
        pinned here as a gap: `required` inside a fragment means
        present *and not an explicit null*, so `{"network_uuid": null}`
        is refused with the same message an omitted `network_uuid`
        gets.

        That closes the arbitrary-network path. The value was reaching
        Network.from_db_by_ref(None, namespace), which builds an
        ObjectFilterCriteria whose null name reads as *no* name filter,
        so the query returns every active network in the namespace and
        one of them is used as though the caller had named it -- a 200
        and an interface on an arbitrary network, measured on the
        hotplug route where no scheduler stands in the way.

        [#4223](https://github.com/shakenfist/shakenfist/issues/4223)
        stays open and keeps its own fix. This stops one caller
        reaching the lookup with a null; the lookup is still wrong for
        the next one who reaches it by another route.
        """
        self.assertEqual(
            [('spec.network_uuid', 'Missing data for required field.')],
            self._findings('networkspec', {'network_uuid': None}))
        # The same answer an omission gets, which is the whole point:
        # one fact, one message (check()'s comment about
        # compiled.required_names says the same at the top level).
        self.assertEqual(
            self._findings('networkspec', {'macaddress': None}),
            self._findings('networkspec', {'network_uuid': None}))

    def test_an_unknown_networkspec_key_is_refused(self):
        """Including iface_uuid, which the handler writes into the
        netdesc itself at external_api/instance.py:455 -- after every
        caller check has run, and never echoed back anywhere a caller
        could read it and return it."""
        self.assertEqual(
            [('spec.iface_uuid', 'Unknown field.')],
            self._findings('networkspec', {
                'network_uuid': 'barry_net', 'iface_uuid': 'anything'}))

    def test_a_boolean_float_is_no_narrower_than_the_handler(self):
        """marshmallow's Boolean takes the usual string spellings, and
        so the schema accepts every one of them -- which is the right
        answer, because a validator must be no narrower than its
        handler, and means `"float": "yes"` stays accepted rather than
        becoming a 400. What is refused is a value which is not a boolean under any
        reading.

        What those spellings *mean* is a separate question, and it is
        `declared_boolean`'s: the handler used to read the raw body
        truthily, for which `"false"` is true."""
        for value in (True, False, 'yes', 'false', 1, 0):
            with self.subTest(value=value):
                self.assertEqual([], self._findings('networkspec', {
                    'network_uuid': 'barry_net', 'float': value}))

        self.assertEqual(
            [('spec.float', 'Not a valid boolean.')],
            self._findings('networkspec', {
                'network_uuid': 'barry_net', 'float': 'nonsense'}))

    # --- videospec -----------------------------------------------------

    def test_a_complete_videospec_is_accepted(self):
        self.assertEqual([], self._findings('videospec', {
            'model': 'cirrus', 'memory': 16384, 'vdi': 'spice'}))
        for vdi in ('vnc', 'spice', 'spiceconcurrent', 'spicedebug'):
            self.assertEqual(
                [], self._findings('videospec', {'vdi': vdi}), vdi)

    def test_any_video_model_is_accepted(self):
        """No enum here either. instance.py:2153 passes the value to
        libvirt.tmpl:206, which renders it as the video model type, so
        the vocabulary is the hypervisor's."""
        self.assertNotIn(
            'enum', api_base.ARGTYPES['videospec']['properties']['model'])
        for model in ('vga', 'cirrus', 'qxl', 'virtio', 'bochs'):
            with self.subTest(model=model):
                self.assertEqual(
                    [], self._findings('videospec', {'model': model}))

    def test_a_video_memory_string_is_still_accepted(self):
        """The documented CLI invocation keeps working, and that is
        worth pinning because the plan twice said it would not.

        The plan as originally written said typing `memory` as an
        integer "breaks the shipped CLI until client-python#398 ships":
        consoles.md:94 documents `--videospec memory=65536` and the
        CLI's parser does `video[s[0]] = s[1]` with no coercion
        (commandline/instance.py:499), putting the *string* "65536" on
        the wire. That was reasoning from an earlier intention to use
        marshmallow's strict=True, which was abandoned precisely so
        that a numeric string still reaches a handler which coerces it,
        and _ExactInteger keeps that width at every depth -- so the
        ordering obligation it named never existed. The documented
        invocation is accepted; what the typing refuses is a value
        int() cannot convert faithfully.
        """
        self.assertEqual([], self._findings('videospec', {
            'model': 'qxl', 'memory': '65536', 'vdi': 'spiceconcurrent'}))
        self.assertEqual([], self._findings(
            'videospec', {'memory': 16384}))

    def test_each_videospec_key_refuses_its_own_bad_value(self):
        for (supplied, expected) in [
                ({'model': 5}, ('spec.model', 'Not a valid string.')),
                ({'memory': 'lots'},
                 ('spec.memory', 'Not a valid integer.')),
                ({'memory': 16384.5},
                 ('spec.memory', 'Not a valid integer.')),
                # The videospec was the starkest of the values
                # accepted in silence: {"model": 5, "memory": "lots",
                # "vdi": 7} is
                # stored verbatim today and surfaces as an
                # AttributeError in a console request much later.
                ({'vdi': 7}, ('spec.vdi', 'Not a valid string.')),
                ({'vdi': 'nonsense'},
                 ('spec.vdi',
                  'Must be one of: vnc, spice, spiceconcurrent, '
                  'spicedebug.'))]:
            with self.subTest(supplied=supplied):
                self.assertEqual(
                    [expected], self._findings('videospec', supplied))

    def test_an_unknown_videospec_key_is_refused(self):
        self.assertEqual(
            [('spec.wombat', 'Unknown field.')],
            self._findings('videospec', {'wombat': 1}))

    # --- properties of the vocabulary itself ---------------------------

    def test_declared_boolean_reads_what_the_compiled_field_accepts(self):
        """The check and the read, keyed on the same two sets.

        This layer is check-only, so a handler gets the raw body and has
        to do its own reading. Every spelling the compiled Boolean calls
        false must read as false, or the published specification is
        blessing a value whose meaning the server inverts -- which is
        what `{"float": "false"}` did, since a non-empty string is true
        to Python.
        """
        for value in fields.Boolean.truthy:
            with self.subTest(value=value):
                self.assertIs(True, validation.declared_boolean(value))
        for value in fields.Boolean.falsy:
            with self.subTest(value=value):
                self.assertIs(False, validation.declared_boolean(value))

        # The case which motivated it, stated as the disagreement it
        # was rather than only as the answer it now gives.
        self.assertTrue(bool('false'))
        self.assertIs(False, validation.declared_boolean('false'))

        # Outside both sets nothing changes: an absent key is false,
        # and anything else keeps the truthiness answer the handler has
        # always given, which is what warn and off still rely on since
        # the schema is not refusing anything there.
        self.assertIs(False, validation.declared_boolean(None))
        self.assertIs(True, validation.declared_boolean('nonsense'))

    def test_the_single_and_array_forms_cannot_drift(self):
        """Definition of done item 3, as an assertion rather than a
        reading.

        A networkspec is declared twice -- as a list on POST /instances
        and as a single object on the interface hotplug endpoint -- and
        the two describing different shapes is the defect the shared
        constant exists to make impossible. Asserted twice over: the
        array token nests the very same Python object, and the two
        render identically through the deep copy swagger_helper() makes.
        """
        for (single, array) in (('networkspec', 'arrayofnetworkspec'),
                                ('diskspec', 'arrayofdiskspec')):
            with self.subTest(token=single):
                self.assertIs(api_base.ARGTYPES[array]['items'],
                              api_base.ARGTYPES[single])
                self.assertEqual(_rendered(single), _rendered(array)['items'])

    def test_the_disk_bus_enum_is_the_set_the_server_accepts(self):
        """An enum is published only where the server already refuses
        a value outside it, so the enum is checked against the refusal
        rather than against the documentation.

        instance._get_disk_device() raises
        InstanceBadDiskSpecification for a bus which is not a key of its
        `bases` dictionary, and external_api/instance.py:686 turns that
        into a 400. `ide` is the value worth naming: usage.md:237 and
        config.DISK_BUS's own description still list it, and it has been
        refused since v0.7.
        """
        published = api_base.ARGTYPES['diskspec']['properties']['bus']['enum']

        for bus in published:
            self.assertIsNotNone(sf_instance._get_disk_device(bus, 0), bus)
        for bus in ('ide', 'banana', ''):
            self.assertRaises(
                exceptions.InstanceBadDiskSpecification,
                sf_instance._get_disk_device, bus, 0)

    def test_the_vdi_enum_is_a_value_the_domain_template_can_render(self):
        """libvirt.tmpl has two arms, `vdi_type == 'vnc'` and
        everything else, and everything else is SPICE. So a vdi value
        which is neither 'vnc' nor a spice variant would be rendered as
        a SPICE console while not being one, and
        instance.allocate_instance_ports() would decide on a TLS port by
        asking the same question a second time (instance.py:1715). Both
        readings are asserted here, against the published enum, so a
        fifth protocol cannot be added to the vocabulary without being
        added to the template."""
        for vdi in api_base.ARGTYPES['videospec']['properties']['vdi']['enum']:
            with self.subTest(vdi=vdi):
                self.assertTrue(vdi == 'vnc' or vdi.startswith('spice'))

    def test_a_structured_token_declares_no_default(self):
        """A risk the plan names explicitly. The compiled path is check
        only: validate_request() discards the deserialised result
        and the handler sees the body the caller sent, so a nested
        load_default would look like it filled in a bus or a vdi and
        would fill in nothing at all. The defaulting at
        external_api/instance.py:833 stays the only defaulting, so no
        field here may carry one.
        """
        # The minimum each token accepts, which for a netdesc is its
        # one required key.
        for (token, minimal) in (('diskspec', {}),
                                 ('networkspec',
                                  {'network_uuid': 'barry_net'}),
                                 ('videospec', {})):
            field = validation._field(_rendered(token))
            for (name, nested) in field.schema.fields.items():
                with self.subTest(token=token, name=name):
                    self.assertIs(marshmallow.missing, nested.load_default)
            # And the minimum deserialises to itself: nothing is
            # invented on the way through.
            with self.subTest(token=token):
                self.assertEqual(minimal, field.deserialize(minimal))

    def test_every_structured_token_refuses_unknown_keys(self):
        """Unknown keys are refused, which the census made
        unconditional: it found no first party caller -- client,
        collection, CI or documentation -- sending an undocumented key
        into any of the three specs."""
        for token in ('diskspec', 'networkspec', 'videospec'):
            with self.subTest(token=token):
                self.assertIs(
                    False, api_base.ARGTYPES[token]['additionalProperties'])
                self.assertEqual(
                    marshmallow.RAISE,
                    validation._field(_rendered(token)).schema.unknown)


class EnumCompilationTestCase(base.ShakenFistTestCase):
    """A published `enum` is a check, not a note to the reader.

    Without this branch in _field(), the first token to publish an
    enum would have described the API as narrower than it is -- a client
    generator refusing a value the server accepts, which is the drift
    the "compile from the rendered specification" design of this module
    exists to prevent, pointed the other way.
    """

    def test_an_enum_becomes_a_membership_check(self):
        field = validation._field(
            {'type': 'string', 'enum': ['vnc', 'spice']})

        self.assertEqual('spice', field.deserialize('spice'))
        with self.assertRaises(marshmallow.ValidationError) as caught:
            field.deserialize('wombat')
        self.assertEqual(
            ['Must be one of: vnc, spice.'], caught.exception.messages)

    def test_an_enum_does_not_fire_on_a_null(self):
        """The property which lets an enum be published on a key whose
        dominant value is an explicit null: the shipped CLI sends
        `'bus': None` and `'type': None` on every create. Every
        compiled field is allow_none=True and marshmallow returns
        before running a validator on a null."""
        field = validation._field(
            {'type': 'string', 'enum': ['disk', 'cdrom']})

        self.assertIsNone(field.deserialize(None))

    def test_a_fragment_with_no_enum_is_unconstrained(self):
        """The two `model` keys' case: an absent enum must leave
        the field taking anything of its type, not silently acquire an
        empty one."""
        field = validation._field({'type': 'string'})

        self.assertEqual([], list(field.validators))
        self.assertEqual('anything', field.deserialize('anything'))
