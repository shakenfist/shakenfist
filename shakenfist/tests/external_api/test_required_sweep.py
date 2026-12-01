# Copyright 2019 Michael Still and contributors

"""Ask every handler what an omission does.

Every parameter declared ``required=True`` outside a route segment was
optional in fact -- the handler gives it a default, so Python has never
raised for a single omission. Enforcing required-ness is therefore a
contract change for all of them, so the declarations were corrected
before enforcement was turned on rather than after. The resulting table
is published in
``docs/plans/PLAN-api-input-validation-phase-06-required.md``.

That correction needs to know, per declaration, what the server does
today when the parameter is not supplied. This file asks by sending
the request, which is what
[#4167](https://github.com/shakenfist/shakenfist/issues/4167) asks for
by name. It is not done by reading the AST because an earlier analysis
of that kind over the same declarations got the answer wrong, by asking
a well formed question about the wrong property.

Three things make an answer here trustworthy, and all three are
deliberate:

* **The enumeration is derived.** ``required_declarations()`` walks
  ``declarations.handlers()`` and reports every body or query parameter
  declared required. A hand written list would silently omit whatever
  it forgot, and "the census found 76 and the table has 76 rows" is a
  definition-of-done item precisely because that is the error mode.
* **Every omission is paired with a control.** ``RECIPES`` carries the
  complete, valid request for each handler and the status it answers.
  A request which 404s because a fixture was not built looks exactly
  like a handler refusing an omission, and the control is what tells
  them apart: it is asserted on every run, so a rotted fixture fails
  this file instead of quietly producing a wrong verdict.
* **The verdicts are pinned.** ``SWEEP`` is the table published in the
  plan. A change in what a handler does with an omission fails here,
  which is what keeps the plan's evidence and the code agreeing while
  the remaining steps act on it.

A verdict is one of three words:

``guarded``
    the handler answers 4xx -- it already refuses the omission, so
    declaring it required changes nothing a client can see.
``faults``
    a 5xx, or an exception was recorded. The omission reaches code
    which cannot cope with it; this is the population #4167 is about.
``accepted``
    2xx or 3xx. The handler does something sensible without it, so the
    declaration is the thing that is wrong.

Nothing here changes a declaration or a handler. This file only
measures.
"""

import json
import shutil
import tempfile
import time
from unittest import mock
from uuid import uuid4

from shakenfist import baseobject
from shakenfist import exceptions
from shakenfist.artifact import Artifact
from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.config import config
from shakenfist.external_api import base as api_base
from shakenfist.external_api import declarations
from shakenfist.external_api import instance as instance_api
from shakenfist.external_api import placement as placement_api
from shakenfist.instance import Instance
from shakenfist.mapping_rule import MappingRule
from shakenfist.namespace_claim import NamespaceClaim
from shakenfist.operations.agentoperation import AgentOperation
from shakenfist.operations.baseoperation import BaseClusterOperation
from shakenfist.tests.external_api.test_request_validation import (
    AuthenticatedStackTestCase)
from shakenfist.trusted_issuer import TrustedIssuer


def _handler_defaults(fn):
    """Which of a handler's parameters have a default, and which it takes.

    Lifted from the census script in the plan's appendix, which is the
    enumeration the census counted. Keeping the same shape means this
    file and that script cannot disagree about which declarations are
    in scope.
    """
    args = fn.args
    positional = args.posonlyargs + args.args
    out = set()
    if args.defaults:
        for a in positional[-len(args.defaults):]:
            out.add(a.arg)
    for a, d in zip(args.kwonlyargs, args.kw_defaults):
        if d is not None:
            out.add(a.arg)
    return out, {a.arg for a in positional} | {a.arg for a in args.kwonlyargs}


# The declarations step 2 moved to ``required=False`` on this file's
# evidence, and the only ones it moved. ``shared`` on
# ``ArtifactsEndpoint.post`` has a real and sensible default in the
# handler's own signature (``shared=False``), so the ``accepted``
# verdict below says the declaration was wrong rather than the handler.
# The other ``accepted`` rows keep ``required=True``, because what
# they accept is a broken operation rather than a sensible default --
# the reasoning for each is in *Step 2: which declarations are really
# required* in the plan. There were five when step 2 measured; the DNS
# ``value`` row moved to ``guarded`` when issue 4248's handler guard
# started refusing the null the omission produced.
#
# They stay in the sweep. The enumeration is derived from the
# declarations, so a relaxed one would otherwise fall out of the census
# and take its measured verdict out of the table with it, and this file
# is where the evidence steps 2 and 3 rest on is re-measured.
RELAXED_BY_STEP_2 = {
    ('ArtifactsEndpoint', 'post', 'shared'),
}


def required_declarations():
    """Every body or query parameter the API declares required.

    Returns ``(class, method, name, location, has_default,
    is_handler_kwarg, declared_required)`` tuples, sorted. Path
    parameters are excluded
    because required-ness there is a tautology: werkzeug does not match
    the route without the segment.

    A declaration named in ``RELAXED_BY_STEP_2`` is included even
    though it no longer says ``required=True``, so that the table below
    keeps covering exactly the declarations step 1 measured.

    Read through ``declarations.declarations()`` rather than by walking
    the decorator here. A census whose whole claim is that it is
    derived from the source must be reading the source the same way the
    published specification and the enforced schemas do -- a second
    walk is a second answer waiting to happen. It also matters that the
    shared helper returns a marker row with None fields for a
    declaration it cannot read statically, where a private copy would
    have to remember to; ``_unreadable`` below turns one into a loud
    failure, because a completeness check which silently skips a row it
    could not parse gives a wrong answer rather than no answer.
    """
    rows = []
    unreadable = []
    for _, _, cls, fn in declarations.handlers():
        have_default, accepted = _handler_defaults(fn)
        for dec in declarations.declarations(fn, cls=cls.name):
            if dec.name is None or dec.location is None:
                unreadable.append('%s.%s' % (cls.name, fn.name))
                continue
            if dec.location not in ('body', 'query'):
                continue
            if (dec.required is not True
                    and (cls.name, fn.name, dec.name)
                    not in RELAXED_BY_STEP_2):
                continue
            rows.append((cls.name, fn.name, dec.name, dec.location,
                         dec.name in have_default, dec.name in accepted,
                         dec.required is True))
    if unreadable:
        raise AssertionError(
            'declarations on %s cannot be read statically, so this census '
            'cannot claim to be complete; test_parameter_declarations.py '
            'audits the same declarations and will say what is wrong with '
            'them' % ', '.join(sorted(set(unreadable))))
    return sorted(rows)


# The one declaration in the census which is not a handler keyword
# argument at all. ``UploadDataEndpoint.post`` declares the raw request
# body with ``api_base.RAW_BODY_PARAMETER``, which is the marker
# compile_parameters() keys ``raw_body`` on -- and a raw body is never
# added to ``required_names``, so this declaration cannot produce a
# missing-required finding and enforcement will never reach it. It is
# swept anyway, because "the count of rows equals the count the census
# script reports" is how the plan holds the table complete.
#
# The census names ``namespace`` on ``AuthFederatedEndpoint.post`` as
# this case. That is wrong: that handler's signature is
# ``post(self, token=None, namespace=None, rule=None)``, so the
# parameter has a default like the other 74. The counts the census
# reports are right; the example is not.
RAW_BODY_DECLARATION = ('UploadDataEndpoint', 'post', 'body')


# A complete, valid request for every handler which declares a required
# body or query parameter, and the status that request answers.
#
# ``url`` is formatted against the fixture attributes built in setUp.
# ``body`` carries every required parameter and whatever else the
# request needs to be valid; ``query`` carries query-located ones.
# ``control`` is asserted on every run: see the module docstring for
# why a sweep without one is not evidence.
#
# Several controls are deliberately not 2xx. Each says why, because
# "the request reached its handler" is the property that matters and a
# 4xx can be the handler's own honest answer to a valid request.
RECIPES = {
    ('ArtifactMetadataEndpoint', 'put'): {
        'url': '/artifacts/{artifact}/metadata/sweepkey',
        'body': {'value': 'sweepvalue'},
        'control': 200,
    },
    ('ArtifactMetadatasEndpoint', 'post'): {
        'url': '/artifacts/{artifact}/metadata',
        'body': {'key': 'sweepkey', 'value': 'sweepvalue'},
        'control': 200,
    },
    ('ArtifactsEndpoint', 'delete'): {
        # Aimed at the empty scratch namespace rather than at system,
        # so the control deletes nothing and the artifact fixture the
        # rows above depend on survives.
        'url': '/artifacts',
        'body': {'confirm': True, 'namespace': 'scratch'},
        'control': 200,
    },
    ('ArtifactsEndpoint', 'post'): {
        'url': '/artifacts',
        'body': {'url': 'http://example.com/sweep.qcow2', 'shared': False},
        'control': 200,
    },
    ('AuthEndpoint', 'post'): {
        # The real key, so the control is the 200 a working client
        # gets. Public, so no token is involved.
        'url': '/auth',
        'body': {'namespace': 'scratch', 'key': 'scratchkey'},
        'control': 200,
        'unauthenticated': True,
    },
    ('AuthFederatedEndpoint', 'post'): {
        # 401: the exchange is refused because the token is not a real
        # one from a real issuer. Minting a valid federated identity
        # would be a whole fixture of its own and would not change what
        # the three argument guards above it do, which is what this
        # sweep is asking about.
        'url': '/auth/federated',
        'body': {'token': 'not-a-real-token', 'namespace': 'scratch',
                 'rule': 'sweeprule'},
        'control': 401,
        'unauthenticated': True,
    },
    ('AuthLoginEndpoint', 'post'): {
        # 401, for the same reason the exchange's control is: the token
        # is not a real one from a real issuer, so the login is refused
        # at the issuer lookup. Minting a real identity would be a
        # fixture of its own and would not change what the single
        # argument guard ahead of that lookup does, which is what this
        # sweep is asking about.
        'url': '/auth/login',
        'body': {'token': 'not-a-real-token'},
        'control': 401,
        'unauthenticated': True,
    },
    ('AuthIssuerEndpoint', 'put'): {
        'url': '/auth/issuers/sweepissuer',
        'body': {'issuer_url': 'https://issuer.example.com',
                 'jwks_uri': 'https://issuer.example.com/jwks',
                 'audience': 'sweep'},
        'control': 200,
    },
    ('AuthIssuersEndpoint', 'post'): {
        # A distinct name and URL per request: an issuer URL is
        # unique by constraint, so a second identical create answers
        # 409 rather than reaching the guards this row is about.
        'url': '/auth/issuers',
        'body': {'name': 'sweepissuer{unique}',
                 'issuer_url': 'https://issuer{unique}.example.com',
                 'jwks_uri': 'https://issuer{unique}.example.com/jwks',
                 'audience': 'sweep'},
        'control': 200,
    },
    ('AuthMetadataEndpoint', 'put'): {
        'url': '/auth/namespaces/scratch/metadata/sweepkey',
        'body': {'value': 'sweepvalue'},
        'control': 200,
    },
    ('AuthMetadatasEndpoint', 'post'): {
        'url': '/auth/namespaces/scratch/metadata',
        'body': {'key': 'sweepkey', 'value': 'sweepvalue'},
        'control': 200,
    },
    ('AuthNamespaceClaimsEndpoint', 'post'): {
        # A namespace holds at most one active claim, so the claim the
        # previous request left behind has to go before the next one
        # can be a valid request rather than a 409.
        'reset': 'clear_namespace_claims',
        'url': '/auth/namespaces/scratch/claims',
        'body': {'limit_cpus': 1, 'limit_memory_mb': 1024,
                 'limit_disk_gb': 10, 'expires_in_seconds': 3600},
        'control': 200,
    },
    ('AuthNamespaceClaimHoldsEndpoint', 'post'): {
        # A 507, and the control for this endpoint rather than an
        # accident: the fixture seeds no node metrics, so the scheduler
        # finds no hypervisor to book the shape on and the booking is
        # refused where a create of the same shape would be. What the
        # control establishes is that the request reached the booking at
        # all, which the 400 an omission answers is visibly different
        # from.
        'reset': 'seed_namespace_claim',
        'url': '/auth/namespaces/scratch/claims/{claim}/holds',
        'body': {'shapes': [{'cpus': 1, 'memory': 1024}]},
        'control': 507,
    },
    ('AuthNamespaceKeyEndpoint', 'put'): {
        'url': '/auth/namespaces/scratch/keys/key1',
        'body': {'key': 'a-replacement-secret'},
        'control': 200,
    },
    ('AuthNamespaceKeysEndpoint', 'post'): {
        'url': '/auth/namespaces/scratch/keys',
        'body': {'key_name': 'sweepkeyname', 'key': 'a-new-secret'},
        'control': 200,
    },
    ('AuthNamespaceRuleEndpoint', 'put'): {
        'url': '/auth/namespaces/scratch/rules/sweeprule',
        'body': {'issuer': 'sweepissuer', 'bound_claims': {'sub': 'someone'},
                 'scopes': ['blob.read'], 'key_ttl': 3600,
                 'key_name_prefix': 'sweep'},
        'control': 200,
    },
    ('AuthNamespaceRulesEndpoint', 'post'): {
        'url': '/auth/namespaces/scratch/rules',
        'body': {'name': 'sweeprule{unique}', 'issuer': 'sweepissuer',
                 'bound_claims': {'sub': 'someone'},
                 'scopes': ['blob.read'], 'key_ttl': 3600,
                 'key_name_prefix': 'sweep'},
        'control': 200,
    },
    ('AuthNamespaceTrustsEndpoint', 'post'): {
        'url': '/auth/namespaces/scratch/trust',
        'body': {'external_namespace': 'system'},
        'control': 200,
    },
    ('AuthNamespacesEndpoint', 'post'): {
        'url': '/auth/namespaces',
        'body': {'namespace': 'sweepnamespace{unique}'},
        'control': 200,
    },
    ('BlobMetadataEndpoint', 'put'): {
        'url': '/blobs/{blob}/metadata/sweepkey',
        'body': {'value': 'sweepvalue'},
        'control': 200,
    },
    ('BlobMetadatasEndpoint', 'post'): {
        'url': '/blobs/{blob}/metadata',
        'body': {'key': 'sweepkey', 'value': 'sweepvalue'},
        'control': 200,
    },
    ('ClusterOperationsEndpoint', 'get'): {
        'url': '/clusteroperations',
        'query': {'target_object_type': 'instance',
                  'target_uuid': '{instance}'},
        'control': 200,
    },
    ('InstanceAgentExecuteEndpoint', 'post'): {
        'url': '/instances/{instance}/agent/execute',
        'body': {'command_line': 'id'},
        'control': 200,
    },
    ('InstanceAgentGetEndpoint', 'post'): {
        'url': '/instances/{instance}/agent/get',
        'body': {'path': '/etc/hostname'},
        'control': 200,
    },
    ('InstanceAgentPutEndpoint', 'post'): {
        'url': '/instances/{instance}/agent/put',
        'body': {'blob_uuid': '{blob}', 'path': '/etc/hostname',
                 'mode': '0644'},
        'control': 200,
    },
    ('InstanceInterfacesEndpoint', 'post'): {
        'url': '/instances/{instance}/interfaces',
        'body': {'network': {'network_uuid': '{network}'}},
        'control': 200,
    },
    ('InstanceMetadataEndpoint', 'put'): {
        'url': '/instances/{instance}/metadata/sweepkey',
        'body': {'value': 'sweepvalue'},
        'control': 200,
    },
    ('InstanceMetadatasEndpoint', 'post'): {
        'url': '/instances/{instance}/metadata',
        'body': {'key': 'sweepkey', 'value': 'sweepvalue'},
        'control': 200,
    },
    ('InstancesEndpoint', 'delete'): {
        # Scoped to the empty scratch namespace, so the instance
        # fixture every other instance row depends on is not deleted
        # out from under them.
        'url': '/instances',
        'body': {'confirm': True, 'namespace': 'scratch'},
        'control': 200,
    },
    ('InstancesEndpoint', 'post'): {
        # 507: this fixture's single node is not a hypervisor, so a
        # well formed create reaches placement and is refused there.
        # That is the same control test_instance_create_validation.py
        # uses, and for the same reason -- a 507 is proof the request
        # got past every guard in the handler, which is what a control
        # here has to establish.
        'url': '/instances',
        'body': {'name': 'sweepinstance', 'cpus': 1, 'memory': 1024,
                 'disk': [{'size': 8}]},
        'control': 507,
    },
    ('InterfaceMetadataEndpoint', 'put'): {
        'url': '/interfaces/{interface}/metadata/sweepkey',
        'body': {'value': 'sweepvalue'},
        'control': 200,
    },
    ('InterfaceMetadatasEndpoint', 'post'): {
        'url': '/interfaces/{interface}/metadata',
        'body': {'key': 'sweepkey', 'value': 'sweepvalue'},
        'control': 200,
    },
    ('LabelEndpoint', 'post'): {
        'url': '/label/sweeplabel',
        'body': {'blob_uuid': '{blob}'},
        'control': 200,
    },
    ('NetworkDNSAddressEndpoint', 'delete'): {
        'url': '/networks/{network}/dns',
        'body': {'name': 'sweephost'},
        'control': 200,
    },
    ('NetworkDNSAddressEndpoint', 'post'): {
        'url': '/networks/{network}/dns',
        'body': {'name': 'sweephost', 'value': '10.9.8.5'},
        'control': 200,
    },
    ('NetworkMetadataEndpoint', 'put'): {
        'url': '/networks/{network}/metadata/sweepkey',
        'body': {'value': 'sweepvalue'},
        'control': 200,
    },
    ('NetworkMetadatasEndpoint', 'post'): {
        'url': '/networks/{network}/metadata',
        'body': {'key': 'sweepkey', 'value': 'sweepvalue'},
        'control': 200,
    },
    ('NetworksEndpoint', 'delete'): {
        # Scoped to scratch for the same reason the other delete-alls
        # are. 202 because this endpoint follows the acknowledge-and-poll
        # contract.
        'url': '/networks',
        'body': {'confirm': True, 'namespace': 'scratch'},
        'control': 202,
    },
    ('NetworksEndpoint', 'post'): {
        'url': '/networks',
        'body': {'netblock': '10.11.12.0/24', 'name': 'sweepnetwork{unique}'},
        'control': 200,
    },
    ('NodeMetadataEndpoint', 'put'): {
        'url': '/nodes/{node}/metadata/sweepkey',
        'body': {'value': 'sweepvalue'},
        'control': 200,
    },
    ('NodeMetadatasEndpoint', 'post'): {
        'url': '/nodes/{node}/metadata',
        'body': {'key': 'sweepkey', 'value': 'sweepvalue'},
        'control': 200,
    },
    ('PlacementEndpoint', 'post'): {
        # A 200 carrying a verdict of "no", which is this endpoint's
        # whole point: the fixture seeds no node metrics, so the
        # placement walk finds no hypervisor and the query answers that
        # the set does not fit. A question which was answered is a
        # successful request whatever the answer, so the control is a
        # 200 rather than the 507 a create would get.
        'url': '/placement',
        'body': {'shapes': [{'cpus': 1, 'memory': 1024}]},
        'control': 200,
    },
    ('UploadDataEndpoint', 'post'): {
        'url': '/upload/{upload}',
        'raw_body': b'some bytes',
        'control': 200,
    },
}


# The answer. One entry per declaration the census finds, mapping to
# ``(status, recorded_exception, verdict)``.
#
# This is the table published under *Sweep results* in
# docs/plans/PLAN-api-input-validation-phase-06-required.md, and steps
# 2 and 3 act on it. It is pinned here rather than merely printed so
# that a handler which starts answering an omission differently fails a
# test instead of silently invalidating the plan's evidence.
#
# No row here records an unfixed defect, and none needs a "known bug"
# label. Step 1 measured seven ``faults``, two of which were bugs
# reachable by a caller who supplied the parameter perfectly well --
# a blob refusal calling a method which does not exist, and a mode
# guard catching the wrong exception. Both were fixed rather than
# pinned, and both rows now read ``guarded``. The five ``faults`` left
# are all the same shape: a null reaching a constructor which refuses
# nulls, on a path nothing but an omission can reach. Enforcement
# closes every one of them, and this file runs at ``warn`` precisely
# to keep measuring what the handler does *without* that enforcement.
# So a ``faults`` row here is the rollback's honest behaviour, not a
# bug someone forgot; there is nothing for a developer to fix and
# nothing for a label to point them at.
SWEEP = {
    ('ArtifactMetadataEndpoint', 'put', 'value'):
        (400, False, 'guarded'),
    ('ArtifactMetadatasEndpoint', 'post', 'key'):
        (400, False, 'guarded'),
    ('ArtifactMetadatasEndpoint', 'post', 'value'):
        (400, False, 'guarded'),
    ('ArtifactsEndpoint', 'delete', 'confirm'):
        (400, False, 'guarded'),
    ('ArtifactsEndpoint', 'post', 'shared'):
        (200, False, 'accepted'),
    ('ArtifactsEndpoint', 'post', 'url'):
        (500, True, 'faults'),
    ('AuthEndpoint', 'post', 'key'):
        (400, False, 'guarded'),
    ('AuthEndpoint', 'post', 'namespace'):
        (400, False, 'guarded'),
    ('AuthFederatedEndpoint', 'post', 'namespace'):
        (400, False, 'guarded'),
    ('AuthFederatedEndpoint', 'post', 'rule'):
        (400, False, 'guarded'),
    ('AuthFederatedEndpoint', 'post', 'token'):
        (400, False, 'guarded'),
    ('AuthLoginEndpoint', 'post', 'token'):
        (400, False, 'guarded'),
    ('AuthIssuerEndpoint', 'put', 'audience'):
        (400, False, 'guarded'),
    ('AuthIssuerEndpoint', 'put', 'issuer_url'):
        (400, False, 'guarded'),
    # jwks_uri was measured `guarded` on both issuer routes and is no
    # longer in the census, because it is no longer declared required:
    # an issuer which publishes an OpenID Connect discovery document
    # says in it where its signing keys are, so omitting the parameter
    # now asks for the published value instead of being a mistake. It
    # is not relaxed in the sense RELAXED_BY_STEP_2 means, which is why
    # it is not listed there: the handler's behaviour changed with it,
    # rather than a correct declaration being corrected. What an
    # omission does now -- a fetch, and a refusal if the fetch fails --
    # is measured in test_issuer_discovery.py.
    ('AuthIssuersEndpoint', 'post', 'audience'):
        (400, False, 'guarded'),
    ('AuthIssuersEndpoint', 'post', 'issuer_url'):
        (400, False, 'guarded'),
    ('AuthIssuersEndpoint', 'post', 'name'):
        (400, False, 'guarded'),
    ('AuthMetadataEndpoint', 'put', 'value'):
        (400, False, 'guarded'),
    ('AuthMetadatasEndpoint', 'post', 'key'):
        (400, False, 'guarded'),
    ('AuthMetadatasEndpoint', 'post', 'value'):
        (400, False, 'guarded'),
    # A booking with no shapes in it books nothing, which is a caller
    # defect rather than a request, so the handler refuses it rather
    # than passing it down to the layer which raises.
    ('AuthNamespaceClaimHoldsEndpoint', 'post', 'shapes'):
        (400, False, 'guarded'),
    ('AuthNamespaceClaimsEndpoint', 'post', 'expires_in_seconds'):
        (400, False, 'guarded'),
    ('AuthNamespaceClaimsEndpoint', 'post', 'limit_cpus'):
        (400, False, 'guarded'),
    ('AuthNamespaceClaimsEndpoint', 'post', 'limit_disk_gb'):
        (400, False, 'guarded'),
    ('AuthNamespaceClaimsEndpoint', 'post', 'limit_memory_mb'):
        (400, False, 'guarded'),
    ('AuthNamespaceKeyEndpoint', 'put', 'key'):
        (400, False, 'guarded'),
    ('AuthNamespaceKeysEndpoint', 'post', 'key_name'):
        (400, False, 'guarded'),
    ('AuthNamespaceRuleEndpoint', 'put', 'bound_claims'):
        (400, False, 'guarded'),
    ('AuthNamespaceRuleEndpoint', 'put', 'issuer'):
        (400, False, 'guarded'),
    ('AuthNamespaceRuleEndpoint', 'put', 'key_name_prefix'):
        (400, False, 'guarded'),
    ('AuthNamespaceRuleEndpoint', 'put', 'key_ttl'):
        (400, False, 'guarded'),
    ('AuthNamespaceRuleEndpoint', 'put', 'scopes'):
        (400, False, 'guarded'),
    ('AuthNamespaceRulesEndpoint', 'post', 'bound_claims'):
        (400, False, 'guarded'),
    ('AuthNamespaceRulesEndpoint', 'post', 'issuer'):
        (400, False, 'guarded'),
    ('AuthNamespaceRulesEndpoint', 'post', 'key_name_prefix'):
        (400, False, 'guarded'),
    ('AuthNamespaceRulesEndpoint', 'post', 'key_ttl'):
        (400, False, 'guarded'),
    ('AuthNamespaceRulesEndpoint', 'post', 'name'):
        (400, False, 'guarded'),
    ('AuthNamespaceRulesEndpoint', 'post', 'scopes'):
        (400, False, 'guarded'),
    ('AuthNamespaceTrustsEndpoint', 'post', 'external_namespace'):
        (400, False, 'guarded'),
    ('AuthNamespacesEndpoint', 'post', 'namespace'):
        (400, False, 'guarded'),
    ('BlobMetadataEndpoint', 'put', 'value'):
        (400, False, 'guarded'),
    ('BlobMetadatasEndpoint', 'post', 'key'):
        (400, False, 'guarded'),
    ('BlobMetadatasEndpoint', 'post', 'value'):
        (400, False, 'guarded'),
    ('ClusterOperationsEndpoint', 'get', 'target_object_type'):
        (400, False, 'guarded'),
    ('ClusterOperationsEndpoint', 'get', 'target_uuid'):
        (400, False, 'guarded'),
    ('InstanceAgentExecuteEndpoint', 'post', 'command_line'):
        (200, False, 'accepted'),
    ('InstanceAgentGetEndpoint', 'post', 'path'):
        (200, False, 'accepted'),
    ('InstanceAgentPutEndpoint', 'post', 'blob_uuid'):
        (404, False, 'guarded'),
    ('InstanceAgentPutEndpoint', 'post', 'mode'):
        (406, False, 'guarded'),
    ('InstanceAgentPutEndpoint', 'post', 'path'):
        (200, False, 'accepted'),
    ('InstanceInterfacesEndpoint', 'post', 'network'):
        (400, False, 'guarded'),
    ('InstanceMetadataEndpoint', 'put', 'value'):
        (400, False, 'guarded'),
    ('InstanceMetadatasEndpoint', 'post', 'key'):
        (400, False, 'guarded'),
    ('InstanceMetadatasEndpoint', 'post', 'value'):
        (400, False, 'guarded'),
    ('InstancesEndpoint', 'delete', 'confirm'):
        (400, False, 'guarded'),
    ('InstancesEndpoint', 'post', 'cpus'):
        (500, True, 'faults'),
    ('InstancesEndpoint', 'post', 'disk'):
        (400, False, 'guarded'),
    ('InstancesEndpoint', 'post', 'memory'):
        (500, True, 'faults'),
    ('InstancesEndpoint', 'post', 'name'):
        (400, False, 'guarded'),
    ('InterfaceMetadataEndpoint', 'put', 'value'):
        (400, False, 'guarded'),
    ('InterfaceMetadatasEndpoint', 'post', 'key'):
        (400, False, 'guarded'),
    ('InterfaceMetadatasEndpoint', 'post', 'value'):
        (400, False, 'guarded'),
    ('LabelEndpoint', 'post', 'blob_uuid'):
        (500, True, 'faults'),
    ('NetworkDNSAddressEndpoint', 'delete', 'name'):
        (406, False, 'guarded'),
    ('NetworkDNSAddressEndpoint', 'post', 'name'):
        (406, False, 'guarded'),
    # Was (200, False, 'accepted') when first measured: the
    # omission was stored as a DNS record pointing at null, which is
    # why the declaration kept required=True. The issue 4248 guard
    # refuses a non-string value in the handler -- the same value is
    # rendered raw into dnsmasq's hosts file -- so the omission now
    # answers 406 at every mode.
    ('NetworkDNSAddressEndpoint', 'post', 'value'):
        (406, False, 'guarded'),
    ('NetworkMetadataEndpoint', 'put', 'value'):
        (400, False, 'guarded'),
    ('NetworkMetadatasEndpoint', 'post', 'key'):
        (400, False, 'guarded'),
    ('NetworkMetadatasEndpoint', 'post', 'value'):
        (400, False, 'guarded'),
    ('NetworksEndpoint', 'delete', 'confirm'):
        (400, False, 'guarded'),
    ('NetworksEndpoint', 'post', 'name'):
        (500, True, 'faults'),
    ('NetworksEndpoint', 'post', 'netblock'):
        (400, False, 'guarded'),
    ('NodeMetadataEndpoint', 'put', 'value'):
        (400, False, 'guarded'),
    ('NodeMetadatasEndpoint', 'post', 'key'):
        (400, False, 'guarded'),
    ('NodeMetadatasEndpoint', 'post', 'value'):
        (400, False, 'guarded'),
    # A query with no shapes in it is not a question, so it is refused
    # in the handler rather than answered "yes, nothing fits anywhere".
    ('PlacementEndpoint', 'post', 'shapes'):
        (400, False, 'guarded'),
    ('UploadDataEndpoint', 'post', 'body'):
        (200, False, 'accepted'),
}


class SweepFixtureTestCase(AuthenticatedStackTestCase):
    """The sweep's fixtures, carrying no tests of its own.

    Split out for the same reason AuthenticatedStackTestCase
    carries no tests: a subclass which wants these fixtures at
    ``enforce`` -- test_nested_required_null.py is the first --
    inherits every test method too, and the sweep below is deliberately
    a ``warn`` measurement whose rows all fail at ``enforce``. A class
    holding a fixture and a class holding the assertions which use it
    are two things, and only the first is reusable.

    Everything here was RequiredSweepTestCase's ``setUp`` and helpers,
    moved unchanged.
    """

    mode = 'warn'

    def setUp(self):
        super().setUp()

        # InstancesEndpoint.post caches its Scheduler in a module
        # global and only builds one if that global is falsy, so a
        # request which reaches placement leaves a real Scheduler
        # behind for every later test in the same worker process --
        # including the ones in test_external_api.py which patch
        # shakenfist.scheduler.Scheduler with a fake in setUp and then
        # never get asked for it. patch.object restores the attribute
        # it saved even though the handler reassigns it, which is the
        # containment wanted here. Copied from
        # test_instance_create_validation.py, where the same escape
        # produced a 507 in unrelated tests.
        # PlacementEndpoint.post caches one the same way and for the
        # same reason, so it needs the same containment.
        for module in (instance_api, placement_api):
            scheduler_patch = mock.patch.object(module, 'SCHEDULER', None)
            scheduler_patch.start()
            self.addCleanup(scheduler_patch.stop)

        # The upload route writes into STORAGE_PATH, which defaults to
        # /srv/shakenfist. A test must not depend on that existing, and
        # must certainly not write to it, so it is redirected at a
        # tempdir for the duration.
        storage = tempfile.mkdtemp(prefix='sf-required-sweep-')
        self.addCleanup(shutil.rmtree, storage, ignore_errors=True)
        saved_storage = config.STORAGE_PATH
        self.addCleanup(setattr, config, 'STORAGE_PATH', saved_storage)
        config.STORAGE_PATH = storage

        # Run as though we are the node the instance is placed on, so
        # redirect_instance_request() runs the handler here rather than
        # proxying it to another node.
        self.node_name = self.mock_mariadb.node_names[0]
        saved_node_uuid = config.NODE_UUID
        saved_node_name = config.NODE_NAME
        self.addCleanup(setattr, config, 'NODE_UUID', saved_node_uuid)
        self.addCleanup(setattr, config, 'NODE_NAME', saved_node_name)
        config.NODE_UUID = self.mock_mariadb.node_uuids[self.node_name]
        config.NODE_NAME = self.node_name

        # An empty namespace for the delete-all routes to be pointed
        # at, so their controls delete nothing.
        self.mock_mariadb.create_namespace('scratch', 'key1', 'scratchkey')

        self.artifact = Artifact.new(
            Artifact.TYPE_OTHER, 'http://example.com/sweep.tgz',
            name='sweepartifact', namespace='system')
        self.artifact.state = Artifact.STATE_CREATED

        self.instance = self.mock_mariadb.create_instance(
            'sweepfixture', namespace='system', set_state=dbo.STATE_CREATED,
            place_on_node=config.NODE_UUID)

        self.network = self.mock_mariadb.create_network(
            'sweepfixturenet', namespace='system', netblock='10.9.8.0/24',
            provide_dhcp=True, provide_dns=True)

        self.interface = self.mock_mariadb.create_network_interface(
            netdesc=self.mock_mariadb.generate_netdesc(str(self.network.uuid)),
            instance_uuid=str(self.instance.uuid))

        # The three agent endpoints refuse an instance whose agent is
        # not ready before they look at anything else, so without this
        # every agent row in the table would record that refusal rather
        # than what the omission does.
        agent_state = mock.patch.object(
            Instance, 'agent_state', new_callable=mock.PropertyMock,
            return_value=baseobject.State(
                value='ready', update_time=time.time()))
        agent_state.start()
        self.addCleanup(agent_state.stop)

        # The issuer routes fetch an OpenID Connect discovery document
        # when one is configured, which is an outbound HTTPS request to
        # whatever the recipe's issuer_url names. A unit suite makes no
        # network calls, so the fetch is refused here instead. Every
        # issuer recipe supplies a jwks_uri, and for those discovery is
        # best effort, so a refusal is audited and the request answers
        # exactly as it did before discovery existed. A subclass which
        # wants a document to be found says so itself --
        # test_boolean_sweep.py's `discover` rows do.
        discovery_patch = mock.patch(
            'shakenfist.oidc_discovery.fetch',
            side_effect=exceptions.OIDCDiscoveryFailed(
                'the sweep fixture publishes no discovery document'))
        discovery_patch.start()
        self.addCleanup(discovery_patch.stop)

        # A trusted issuer and a mapping rule, so the two PUT routes
        # which resolve one by name reach their handlers instead of
        # answering 404.
        self.issuer = TrustedIssuer.new(
            'sweepissuer', 'https://issuer.example.com',
            'https://issuer.example.com/jwks', 'sweep')
        self.rule = MappingRule.new(
            'scratch', 'sweeprule', issuer='sweepissuer',
            bound_claims={'sub': 'someone'}, scopes=['blob.read'],
            key_ttl=3600, key_name_prefix='sweep')

        # Blobs and uploads have no storage in MockMariaDB, so their
        # lookups are stubbed the way test_blob_data_bounds.py stubs
        # them. Keyed on the uuid rather than answering unconditionally,
        # because a stub which resolves anything resolves None too --
        # and "the handler accepted a missing blob_uuid" would then be
        # a property of this fixture rather than of the handler. That is
        # exactly the wrong-answer-dressed-as-a-real-one the controls
        # above exist to catch, arriving by a route a control cannot
        # see.
        self.blob_uuid = str(uuid4())
        blob = mock.MagicMock()
        blob.uuid = self.blob_uuid
        # Real values for the fields an external view serialises: a
        # MagicMock reaches flask_restful's json encoder and raises
        # outside the decorator stack, where the API's own error
        # handling cannot see it.
        blob.size = 1024
        blob.ref_count = 1
        blob.depends_on = None
        blob.locations = []
        blob_patch = mock.patch(
            'shakenfist.blob.Blob.from_db',
            side_effect=lambda u, *a, **kw: (
                blob if u and str(u) == self.blob_uuid else None))
        blob_patch.start()
        self.addCleanup(blob_patch.stop)

        self.upload_uuid = str(uuid4())
        upload = mock.MagicMock()
        upload.uuid = self.upload_uuid
        upload.node = config.NODE_NAME
        upload_patch = mock.patch(
            'shakenfist.upload.Upload.from_db',
            side_effect=lambda u, *a, **kw: (
                upload if u and str(u) == self.upload_uuid else None))
        upload_patch.start()
        self.addCleanup(upload_patch.stop)

        # Two reads MockMariaDB does not model, each of which reaches
        # for a real MariaDB and raises RuntimeError('MARIADB_HOST not
        # configured'). Stubbing them is what lets the cluster
        # operations listing and the label create answer 200; neither
        # is reachable before the guards this file measures.
        ops_patch = mock.patch(
            'shakenfist.mariadb.list_cluster_operations_for_target',
            return_value=[])
        ops_patch.start()
        self.addCleanup(ops_patch.stop)
        hash_patch = mock.patch(
            'shakenfist.mariadb.get_valid_hash', return_value=None)
        hash_patch.start()
        self.addCleanup(hash_patch.stop)

        # No worker runs in a unit test, so an operation a handler
        # waits on never reaches a terminal state: raise_for_error()
        # spends API_ASYNC_WAIT seconds polling and then answers 500.
        # Standing in for "a worker exists and the operation
        # succeeded" is what lets the two DNS routes be asked about
        # their parameters at all.
        completed = mock.MagicMock()
        completed.state.value = BaseClusterOperation.STATE_COMPLETE
        poll_patch = mock.patch(
            'shakenfist.operations.baseoperation.poll_until_terminal',
            return_value=completed)
        poll_patch.start()
        self.addCleanup(poll_patch.stop)

        # One agent operation for a dependency edge to name. A
        # depends_on or runs_after edge is refused unless it names an
        # operation which already exists in a namespace the caller can
        # read, so without this every row which carries an edge would
        # record that refusal rather than what it is measuring. It is
        # deliberately not enqueued on the instance: nothing here needs
        # it to be dispatchable, and the instance's queue is read by
        # other rows.
        self.agentop = AgentOperation.new(
            str(uuid4()), 'system', str(self.instance.uuid),
            [{'command': 'execute', 'commandline': 'true'}])

        self.fixtures = {
            'agentop': str(self.agentop.uuid),
            'artifact': str(self.artifact.uuid),
            'instance': str(self.instance.uuid),
            'network': str(self.network.uuid),
            'interface': str(self.interface.uuid),
            'node': self.node_name,
            'blob': self.blob_uuid,
            'upload': self.upload_uuid,
            # Seeded per request by seed_namespace_claim(), because the
            # claim create recipe clears every claim to make its own
            # request valid. Present here so a recipe which names it
            # without asking for the reset fails as a missing claim
            # rather than as a KeyError in the substitution.
            'claim': '',
        }

        # Several recipes create an object whose name or URL is unique
        # by constraint, and every recipe is sent more than once (a
        # control and then one omission per parameter). Without a
        # distinct value per request the second control answers 409 and
        # the sweep measures the collision instead of the handler.
        self.unique = 0

    def clear_namespace_claims(self):
        """Forget every capacity claim, so a create can be valid again."""
        self.mock_mariadb.namespace_claims.clear()

    def seed_namespace_claim(self):
        """A fresh active claim for the hold routes to hang off.

        Built per request rather than once in setUp, because the claim
        create recipe clears every claim to make its own request valid
        and the recipes are not ordered against each other. Created
        through the object so it has the object row arg_is_claim_ref()
        resolves, which a seeded table row alone would not give it.
        """
        self.mock_mariadb.namespace_claims.clear()
        claim = NamespaceClaim.new('scratch', 40, 81920, 2000, 3600)
        self.fixtures['claim'] = str(claim.uuid)

    def _resolve(self, value):
        """Substitute fixture uuids into a recipe value."""
        if isinstance(value, str):
            return value.format(unique=self.unique, **self.fixtures)
        if isinstance(value, dict):
            return {k: self._resolve(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._resolve(v) for v in value]
        return value

    def _request(self, method, recipe, omit=None):
        """Send one request, and say what came back.

        Returns ``(status, recorded, body)``, where ``recorded`` says
        whether an exception record was written -- which is how this
        codebase records a server fault (``record_exception`` in
        ``shakenfist/external_api/base.py``, which calls
        ``shakenfist.util.exceptions.record_exception``; the base test
        case already replaces that with a mock, so this counts its
        calls rather than installing a second spy). The body rides
        along so a failure says what the server actually answered,
        truncated because it only has to be readable in a failure
        message.
        """
        status, recorded, response = self._send(method, recipe, omit=omit)
        return status, recorded, response.get_data(as_text=True)[:200]

    def _send(self, method, recipe, omit=None):
        """Send one request and return ``(status, recorded, response)``.

        The whole response, for a caller which needs to read the body
        rather than only quote it -- test_boolean_sweep.py compares one
        key of it across four requests. ``_request`` above is the
        truncating wrapper this file's own sweep uses.
        """
        self.unique += 1
        if recipe.get('reset'):
            getattr(self, recipe['reset'])()
        url = self._resolve(recipe['url'])
        query = self._resolve(recipe.get('query', {}))
        body = self._resolve(recipe.get('body', {}))
        raw = recipe.get('raw_body')

        if omit is not None:
            query.pop(omit, None)
            body.pop(omit, None)
            if raw is not None and omit == api_base.RAW_BODY_PARAMETER:
                raw = b''

        if query:
            url = '%s?%s' % (url, '&'.join(
                '%s=%s' % (k, v) for k, v in sorted(query.items())))

        headers = {}
        if not recipe.get('unauthenticated'):
            headers['Authorization'] = self.token

        kwargs = {'headers': headers}
        if raw is not None:
            kwargs['data'] = raw
        elif recipe.get('body') is not None:
            kwargs['data'] = json.dumps(body)
            kwargs['content_type'] = 'application/json'

        before = self.mock_record_exception.call_count
        response = getattr(self.client, method)(url, **kwargs)
        recorded = self.mock_record_exception.call_count > before
        return response.status_code, recorded, response

    @staticmethod
    def _verdict(status, recorded):
        if recorded or status >= 500:
            return 'faults'
        if status >= 400:
            return 'guarded'
        return 'accepted'


class RequiredSweepTestCase(SweepFixtureTestCase):
    """Every declared-required parameter, omitted once, through the stack.

    Inherits the whole decorator stack and a real authenticated client
    from AuthenticatedStackTestCase for the reason that class
    documents: a handler tested in isolation and the deployed behaviour
    were found to give different answers.

    Runs at ``warn``, not ``enforce``. A missing-required finding is no
    longer filtered out of the enforceable set, so an ``enforce`` run
    now answers a generic ``<parameter>: declared required but not
    supplied`` for every omission before any handler sees it -- the
    validation layer's answer, not the handler's, and the opposite of
    what this file exists to measure. ``warn`` still runs ``check()``
    and still logs every finding (so an operator who rolls back to it
    keeps the same observability), it just does not act on one, so a
    request reaches its handler exactly as it did before enforcement
    and the table below still describes real handler behaviour. That
    also makes every one of the 76 rows, not merely the ``guarded`` and
    ``faults`` ones, evidence that ``warn`` reproduces the
    pre-enforcement answers.

    The fixtures are SweepFixtureTestCase's, which is that class's
    whole reason for existing: this one's ``mode`` is load bearing and
    a subclass cannot change it without taking these four tests along.
    """

    def test_every_required_declaration_has_a_recipe(self):
        """No declaration is swept by accident or skipped by omission.

        The enumeration is derived from the source, so a declaration
        added without a recipe fails here rather than quietly falling
        out of the table the rest of this phase is built on.
        """
        declared = {(cls, method)
                    for cls, method, _, _, _, _, _
                    in required_declarations()}
        self.assertEqual(
            set(), declared - set(RECIPES),
            'a handler declares a required parameter and has no recipe')
        self.assertEqual(
            set(), set(RECIPES) - declared,
            'a recipe names a handler which declares nothing required')

    def test_the_census_still_finds_seventy_seven(self):
        """The census's premise, re-asked here.

        D32 and D35 both rest on the shape of this census rather than
        on its exact total, but a number that has moved means the table
        below is describing a different API than the one in the tree.

        Counted over the declarations step 1 measured, which is the
        declarations now saying ``required=True`` plus the ones step 2
        relaxed. The census script in the plan's appendix knows nothing
        about the latter, so it reports one fewer per relaxed
        declaration from step 2 onwards.

        The census was 76 until the placement query arrived, whose
        shape list is the one declaration added since -- an endpoint
        which takes a required body parameter joins this table, and the
        number moving is how that obligation is noticed. It then went
        to 75 when ``jwks_uri`` stopped being required on the two
        issuer routes, which is the first time a declaration has left
        this census because the server genuinely stopped requiring it;
        the two rows it took with it are commented where they were in
        the table above. It is back to 76 with the arrival of human
        login, whose one required body parameter is the identity token.
        It is 77 with the arrival of shape holds, whose booking route
        takes a required list of shapes -- the same obligation the
        placement query's shape list created, for the same reason.
        """
        rows = required_declarations()
        self.assertEqual(77, len(rows))
        self.assertEqual(76, len([r for r in rows if r[4]]))
        self.assertEqual(0, len([r for r in rows if not r[4] and r[5]]))
        self.assertEqual(1, len([r for r in rows if not r[5]]))
        self.assertEqual(
            [RAW_BODY_DECLARATION],
            [(r[0], r[1], r[2]) for r in rows if not r[5]])

    def test_step_2_relaxed_exactly_what_it_said_it_did(self):
        """The declarations step 2 moved, held where it put them.

        Each of these was measured ``accepted`` below and judged to
        have a sensible default, so it is declared optional. Every
        other row in the table still claims to be required, including
        the ``accepted`` ones the step deliberately left alone --
        pinning both directions means neither a quiet revert nor a
        later mechanical sweep of the remaining ``accepted`` rows can
        happen without this file saying so.
        """
        relaxed = {(r[0], r[1], r[2]) for r in required_declarations()
                   if not r[6]}
        self.assertEqual(RELAXED_BY_STEP_2, relaxed)

    def test_the_sweep(self):
        """The measurement, and the whole of this step's evidence.

        One test rather than 76, because the fixture is expensive and
        because the failure worth reading is the whole diff against the
        published table rather than the first row that moved.
        """
        mismatches = []
        actual = {}
        for cls, method, name, _, _, _, _ in required_declarations():
            recipe = RECIPES[(cls, method)]

            control, control_recorded, body = self._request(method, recipe)
            if (control, control_recorded) != (recipe['control'], False):
                mismatches.append(
                    '%s.%s: the control request (nothing omitted) answered '
                    '%s recorded=%s %s, not %s -- the fixture is wrong, so no '
                    'verdict from it can be trusted'
                    % (cls, method, control, control_recorded, body,
                       recipe['control']))
                continue

            status, recorded, body = self._request(method, recipe, omit=name)
            verdict = self._verdict(status, recorded)
            actual[(cls, method, name)] = (status, recorded, verdict)

            expected = SWEEP.get((cls, method, name))
            if expected != (status, recorded, verdict):
                mismatches.append(
                    '%s.%s %s: %r, published as %r -- %s'
                    % (cls, method, name, (status, recorded, verdict),
                       expected, body))

        self.assertEqual(
            [], mismatches,
            'the sweep no longer agrees with the table published in '
            'docs/plans/PLAN-api-input-validation-phase-06-required.md:\n'
            + '\n'.join(mismatches))
        self.assertEqual(
            set(SWEEP), set(actual),
            'the published table and the sweep cover different parameters')
