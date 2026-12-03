# Copyright 2019 Michael Still and contributors

"""The 507 capacity-refusal helper, standalone.

This module exercises ``capacity_error()`` directly rather than through
a Flask app or a real endpoint; the wiring to the two create-path
branches is tested in ``tests/test_external_api.py``.

The response body is assembled a second time, in this repository,
because ``sf_api.error()`` itself lives in ``shakenfist-utilities`` (a
pinned third-party dependency) and cannot be edited here.
``capacity_error()`` replaces ``sf_api.error()``'s body wholesale
rather than patching it, so a
``shakenfist-utilities`` upgrade that renames or restructures the
``error``/``status`` keys cannot drop our ``stage``/``transient``
fields -- they are never derived from the upstream body in the first
place. The real risk is the inverse: our 507 quietly becoming the only
error response in the API whose ``error``/``status`` keys no longer
match the other 305 ``sf_api.error()`` call sites, because nothing here
would notice a drift in a shape we only mirror.
``test_sf_api_error_shape_canary`` below exists for that.

The body tests assert the *whole* decoded body by equality, not by
membership of the new keys, so that a bug in this module's own
re-serialisation fails here too.
"""

import ast
import inspect
import json
import os

from shakenfist_utilities import api as sf_api

from shakenfist import constants
from shakenfist.constants import CAPACITY_CLAIM_STAGE
from shakenfist.constants import CAPACITY_GUARD_STAGE
from shakenfist.constants import CAPACITY_HELD_STAGE
from shakenfist.external_api import base as api_base
from shakenfist.operations.baseoperation import BaseClusterOperation
from shakenfist.tests import base


class CapacityErrorTestCase(base.ShakenFistTestCase):
    def test_transient_body_and_headers(self):
        resp = api_base.capacity_error(
            'no nodes remaining at scheduling stage sufficient_idle_cpu',
            'sufficient_idle_cpu')

        self.assertEqual(507, resp.status_code)
        self.assertEqual(
            str(api_base.TRANSIENT_RETRY_AFTER_SECONDS),
            resp.headers.get('Retry-After'))

        # Whole-body equality, not assertIn / per-key membership: see the
        # module docstring.
        self.assertEqual(
            {
                'error': 'no nodes remaining at scheduling stage sufficient_idle_cpu',
                'status': 507,
                'stage': 'sufficient_idle_cpu',
                'transient': True,
            },
            json.loads(resp.get_data(as_text=True)))

    def test_permanent_stage_is_refused_without_a_retry(self):
        # cpu_max_per_instance fires when the request asks for more
        # vCPUs than any node's per-instance maximum. Deleting every
        # instance in the cluster would not satisfy it, so the refusal
        # is published with the stage intact but no promise of
        # retry-worthiness and no Retry-After for a client to sleep on.
        resp = api_base.capacity_error(
            'No nodes remaining at scheduling stage cpu_max_per_instance',
            'cpu_max_per_instance')

        self.assertEqual(507, resp.status_code)
        self.assertNotIn('Retry-After', resp.headers)
        self.assertEqual(
            {
                'error': 'No nodes remaining at scheduling stage cpu_max_per_instance',
                'status': 507,
                'stage': 'cpu_max_per_instance',
                'transient': False,
            },
            json.loads(resp.get_data(as_text=True)))

    def test_unrecognised_stage_is_not_transient(self):
        # Including 'unknown', the create path's fallback for a refusal
        # that arrived carrying no stage at all. Refusing to promise
        # retry-worthiness is the safe direction to be wrong in: the
        # cost is one refusal a client could have retried, against a
        # client spinning on an impossible request until its deadline.
        for stage in ['unknown', 'a_stage_nobody_has_classified']:
            resp = api_base.capacity_error('refused', stage)

            self.assertNotIn('Retry-After', resp.headers)
            self.assertEqual(
                {
                    'error': 'refused',
                    'status': 507,
                    'stage': stage,
                    'transient': False,
                },
                json.loads(resp.get_data(as_text=True)))

    def test_capacity_guard_stage(self):
        # The admission-guard branch has no single filter stage to
        # report, so it publishes the constant rather than inventing a
        # per-candidate summary. It is transient because what reaches it
        # is cluster or node capacity, which a concurrent delete or a
        # reconciler pass moves: a walk refused by the namespace's own
        # claim at every candidate is published under the claim stage
        # instead, and that one is not transient.
        resp = api_base.capacity_error(
            'schedule failed, every candidate refused by capacity guard',
            CAPACITY_GUARD_STAGE)

        self.assertEqual(
            str(api_base.TRANSIENT_RETRY_AFTER_SECONDS),
            resp.headers.get('Retry-After'))
        self.assertEqual(
            {
                'error': 'schedule failed, every candidate refused by capacity guard',
                'status': 507,
                'stage': 'capacity_guard',
                'transient': True,
            },
            json.loads(resp.get_data(as_text=True)))

    def test_a_claim_refusal_is_a_403_naming_the_claim(self):
        # A namespace which has used the capacity it claimed is not a
        # full cluster: the room exists, and the ceiling the namespace
        # declared for itself is what refused. So this is the one
        # capacity refusal that is not a 507, and the one a client must
        # not wait out -- no wait returns quota the namespace is itself
        # holding, so there is nothing to sleep on and no Retry-After
        # to sleep for.
        resp = api_base.claim_capacity_error(
            '9c9d6c96-1dc7-4f53-9f50-7b9e3a1c6a21',
            [{'dimension': 'cpus', 'limit': 16.0, 'used': 15.0,
              'requested': 3.0, 'exceeded': True, 'shortfall': 2.0},
             {'dimension': 'memory_mb', 'limit': 65536.0, 'used': 1024.0,
              'requested': 1024.0, 'exceeded': False, 'shortfall': 0.0}])

        self.assertEqual(403, resp.status_code)
        self.assertNotIn('Retry-After', resp.headers)

        # Whole-body equality, not per-key membership: see the module
        # docstring. The dimension which did not refuse is absent, and
        # the ones which did carry the four figures a capacity refusal
        # publishes anywhere in this API -- the ceiling, what is spoken
        # for, what was asked for and how far over that puts it. One
        # entry shape, because a namespace claim's own refusal of a
        # booking publishes the same array and its sentence quotes the
        # request rather than the shortfall; a client reading both
        # should need one parser. Not published: the guard's working --
        # whether the comparison charged the request, how much of a
        # node's usage a holder has booked, the demand terms -- which
        # the denial detail the handler was handed also contains.
        self.assertEqual(
            {
                'error':
                    'namespace capacity claim '
                    '9c9d6c96-1dc7-4f53-9f50-7b9e3a1c6a21 cannot admit this '
                    'instance: it is over on cpus by 2. Grow the claim or '
                    'delete instances in this namespace.',
                'status': 403,
                'stage': 'capacity_claim',
                'transient': False,
                'claim': '9c9d6c96-1dc7-4f53-9f50-7b9e3a1c6a21',
                'dimensions': [
                    {'dimension': 'cpus', 'limit': 16.0, 'used': 15.0,
                     'requested': 3.0, 'shortfall': 2.0},
                ],
            },
            json.loads(resp.get_data(as_text=True)))

    def test_a_claim_refusal_without_detail_recommends_nothing(self):
        # The claim's uuid comes from the row the guarded UPDATE named,
        # and the per-dimension figures from a read taken after that
        # transaction rolled back. A claim deleted between the two
        # leaves a refusal which can say which claim refused and
        # nothing else -- and a body telling an operator to grow a
        # claim by two vCPUs is worse than one that says nothing, when
        # the claim is already gone. The empty list is how a client
        # tells "no detail" from "nothing was over".
        resp = api_base.claim_capacity_error(
            '9c9d6c96-1dc7-4f53-9f50-7b9e3a1c6a21', [])

        self.assertEqual(403, resp.status_code)
        self.assertNotIn('Retry-After', resp.headers)
        body = json.loads(resp.get_data(as_text=True))
        self.assertEqual(
            {
                'error':
                    'namespace capacity claim '
                    '9c9d6c96-1dc7-4f53-9f50-7b9e3a1c6a21 refused this '
                    'instance. The claim could not be read back after the '
                    'refusal, so what it is over by is not reported.',
                'status': 403,
                'stage': 'capacity_claim',
                'transient': False,
                'claim': '9c9d6c96-1dc7-4f53-9f50-7b9e3a1c6a21',
                'dimensions': [],
            },
            body)
        # Said as a property rather than only as a literal, because the
        # literal above is what a reword changes and this is what must
        # survive one.
        self.assertIn('9c9d6c96-1dc7-4f53-9f50-7b9e3a1c6a21', body['error'])
        self.assertNotIn('Grow', body['error'])

    def test_a_refusal_with_nothing_exceeded_reports_the_whole_set(self):
        # The step between the two cases above. The guarded UPDATE
        # refused, so the refusal is real, but the read-back taken after
        # the rollback shows every dimension inside its limit -- a
        # sibling delete in between is enough. Reporting nothing here
        # would be worse than reporting everything: the operator is left
        # with a refusal and no figures. So the whole set is published,
        # which is the rule every capacity refusal in this API shares,
        # and no shortfall is quoted against a dimension which is not
        # over by anything.
        resp = api_base.claim_capacity_error(
            '9c9d6c96-1dc7-4f53-9f50-7b9e3a1c6a21',
            [{'dimension': 'cpus', 'limit': 16.0, 'used': 1.0,
              'requested': 3.0, 'exceeded': False, 'shortfall': 0.0},
             {'dimension': 'memory_mb', 'limit': 65536.0, 'used': 1024.0,
              'requested': 1024.0, 'exceeded': False, 'shortfall': 0.0}])

        self.assertEqual(403, resp.status_code)
        body = json.loads(resp.get_data(as_text=True))
        self.assertEqual(
            ['cpus', 'memory_mb'],
            [d['dimension'] for d in body['dimensions']])
        self.assertIn('it is over on cpus, memory_mb.', body['error'])
        # No invented number: "by 0" would be a recommendation to grow
        # a claim by nothing.
        self.assertNotIn('by 0', body['error'])

    def test_the_claim_stage_is_classified_as_neither_kind(self):
        # A claim refusal is a third kind of refusal and is in neither
        # set on purpose: not transient, because no wait returns quota
        # the namespace is holding, and not permanent in the sense that
        # set documents, because deleting the namespace's own instances
        # or growing its claim does clear it. False is the answer the
        # absence produces, and the answer it wants.
        self.assertFalse(
            constants.capacity_refusal_is_transient(CAPACITY_CLAIM_STAGE))
        self.assertNotIn(
            CAPACITY_CLAIM_STAGE, constants.TRANSIENT_CAPACITY_STAGES)
        self.assertNotIn(
            CAPACITY_CLAIM_STAGE, constants.PERMANENT_CAPACITY_STAGES)

    def test_the_held_stage_is_classified_as_neither_kind(self):
        # A refusal caused by room another capacity claim has booked is
        # a fourth kind, and it is in neither set for the same shape of
        # reason as the claim stage: not transient, because a booking is
        # room nothing is using, so no teardown returns it and no wait
        # shortens it, and not permanent either, because the holder
        # spending or releasing it clears it. False is the answer the
        # absence produces, and the answer it wants.
        self.assertFalse(
            constants.capacity_refusal_is_transient(CAPACITY_HELD_STAGE))
        self.assertNotIn(
            CAPACITY_HELD_STAGE, constants.TRANSIENT_CAPACITY_STAGES)
        self.assertNotIn(
            CAPACITY_HELD_STAGE, constants.PERMANENT_CAPACITY_STAGES)

    def test_the_held_stage_is_published_as_a_non_transient_507(self):
        # The stage decides the status, the transient flag and the
        # header all three, so the published shape is asserted here as
        # well as the classification above: a 507, because there is
        # nowhere to put the instance, and no Retry-After, because
        # waiting is not what clears it.
        resp = api_base.capacity_error(
            'no node had capacity for this instance, 2 candidates refused '
            'it because the room they have left is booked by a capacity '
            'claim', CAPACITY_HELD_STAGE)

        self.assertEqual(507, resp.status_code)
        self.assertNotIn('Retry-After', resp.headers)
        self.assertEqual(
            {
                'error':
                    'no node had capacity for this instance, 2 candidates '
                    'refused it because the room they have left is booked '
                    'by a capacity claim',
                'status': 507,
                'stage': 'capacity_held',
                'transient': False,
            },
            json.loads(resp.get_data(as_text=True)))

    def test_the_held_stage_is_re_exported_from_the_api_layer(self):
        # Handlers reach the vocabulary as api_base.<name>; the
        # definition is in constants so the instance's own refusal
        # record cannot disagree with the API's.
        self.assertIs(constants.CAPACITY_HELD_STAGE,
                      api_base.CAPACITY_HELD_STAGE)
        self.assertEqual('capacity_held', api_base.CAPACITY_HELD_STAGE)

    def test_retry_after_constant(self):
        # D31: 15 seconds, fixed.
        self.assertEqual(15, api_base.TRANSIENT_RETRY_AFTER_SECONDS)

    def test_retry_after_matches_the_defer_default(self):
        """Pin the second literal the constant's comment appeals to.

        ``TRANSIENT_RETRY_AFTER_SECONDS``' comment justifies 15 by
        saying it is how long the server itself waits before
        re-examining deferred work. That is two independently written
        literals, not one definition: nothing imports the other. This
        asserts the claim rather than trusting it, so moving either one
        fails here instead of leaving the comment quietly untrue.
        """
        default = inspect.signature(BaseClusterOperation.defer).parameters['delay'].default

        self.assertEqual(15.0, default)
        self.assertEqual(
            float(api_base.TRANSIENT_RETRY_AFTER_SECONDS), float(default))

    def test_the_api_and_the_instance_share_one_classification(self):
        """One definition, two publishers (issue 4568).

        The 507 body and the instance's error_transient field have to
        agree about the same refusal, so the sets live in
        shakenfist.constants and ``capacity_error()`` reads them through
        the same helper the instance does. Re-exported here because the
        API is where they were written and where they are still looked
        for.
        """
        self.assertIs(constants.TRANSIENT_CAPACITY_STAGES,
                      api_base.TRANSIENT_CAPACITY_STAGES)
        self.assertIs(constants.PERMANENT_CAPACITY_STAGES,
                      api_base.PERMANENT_CAPACITY_STAGES)

    def test_the_classification_helper_answers_each_kind_of_stage(self):
        self.assertTrue(
            constants.capacity_refusal_is_transient('sufficient_idle_cpu'))
        self.assertTrue(
            constants.capacity_refusal_is_transient(CAPACITY_GUARD_STAGE))
        self.assertFalse(
            constants.capacity_refusal_is_transient('cpu_max_per_instance'))

        # A stage in neither set -- an affinity refusal, the 'unknown'
        # fallback, and the empty string an exception carries when
        # nothing set one -- is not transient. Refusing to promise
        # retry-worthiness is the safe direction to be wrong in.
        for stage in ('affinity_constraints', 'unknown', ''):
            self.assertFalse(
                constants.capacity_refusal_is_transient(stage), stage)

    def test_every_scheduler_stage_is_classified(self):
        """No scheduler filter stage may go unclassified.

        The two sets in ``external_api/base.py`` are written by hand,
        and a stage added to or renamed in ``scheduler.py`` would
        otherwise fall silently into the non-transient default -- a
        genuine capacity shortage published as not worth retrying, with
        nothing to notice. Derive the stage names from the source, the
        way ``test_openapi_spec.py`` derives its completeness from the
        published specification.

        The ``affinity_constraints`` stage is excluded because it
        passes an ``exception_class``: it raises
        ``AffinityConstraintUnsatisfiable``, which the create path
        answers with a 409 and never reaches this helper.
        """
        from shakenfist import scheduler

        source = os.path.abspath(scheduler.__file__)
        tree = ast.parse(open(source).read())

        stages = set()
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if not isinstance(func, ast.Attribute):
                continue
            if func.attr != '_log_and_raise_on_error':
                continue
            # Skip only the one site which is answered 409 rather than
            # 507, named explicitly: skipping every call which merely
            # passes exception_class would also skip a future
            # 507-answered subclass, whose stage would then fall
            # silently into the non-transient default -- the exact
            # failure this check exists to prevent.
            if any(kw.arg == 'exception_class'
                   and isinstance(kw.value, ast.Attribute)
                   and kw.value.attr == 'AffinityConstraintUnsatisfiable'
                   for kw in node.keywords):
                continue
            stage = node.args[1]
            self.assertIsInstance(
                stage, ast.Constant,
                'A scheduler stage name is no longer a literal, so this '
                'check can no longer enumerate the stages')
            stages.add(stage.value)

        # A sanity floor: if the AST walk silently stopped matching, an
        # empty set would pass the comparison below vacuously.
        self.assertIn('sufficient_idle_cpu', stages)
        self.assertIn('cpu_max_per_instance', stages)

        classified = (api_base.TRANSIENT_CAPACITY_STAGES
                      | api_base.PERMANENT_CAPACITY_STAGES)
        self.assertEqual(
            set(), stages - classified,
            'Scheduler stages which reach capacity_error() but are in '
            'neither TRANSIENT_CAPACITY_STAGES nor '
            'PERMANENT_CAPACITY_STAGES; they will be published as not '
            'worth retrying, which may be wrong')

        # The guard stage is not a scheduler stage, so it is the only
        # classified name that may be absent from the source walk. The
        # claim and held stages are not scheduler stages either, but
        # neither of them is classified -- both are in neither set,
        # which is what says "no wait clears this" -- so they are
        # correctly absent from both sides of this comparison rather
        # than being exceptions to it.
        self.assertEqual(
            {CAPACITY_GUARD_STAGE}, classified - stages,
            'A classified stage name no longer matches any raise site in '
            'scheduler.py')

    def test_sf_api_error_shape_canary(self):
        """Pin the shape of a third-party function, not of our own code.

        ``sf_api.error()`` (``shakenfist_utilities.api.error``) is not
        ours to change -- it is pinned at ``pyproject.toml:38`` -- and
        ``capacity_error()`` deliberately mirrors its ``{'error': ...,
        'status': ...}`` shape rather than extending it, per D28.
        Nothing else in this repository asserts that shape directly, so
        a ``shakenfist-utilities`` upgrade that renames or restructures
        it would otherwise go unnoticed until our 507 was the only
        error response in the API that looked different from the other
        305 ``sf_api.error()`` call sites. This canary fails first,
        here, and says "re-sync" instead.
        """
        resp = sf_api.error(507, 'some message', suppress_traceback=True)

        self.assertEqual(
            {'error': 'some message', 'status': 507},
            json.loads(resp.get_data(as_text=True)))
