# Copyright 2026 Michael Still and contributors
"""Shape holds and the placement dry run, against a real cluster.

A claim is aggregate room somewhere in the cluster. A **hold** is room
for one shape on one named node, booked inside that claim, so a later
create of that shape has somewhere to go which no other placement can
take first. The **placement dry run** is the other half of the same
story: the scheduler's own answer to "could I create these", given
before anything is created.

Why this file exists
--------------------

Every value crossing between this repository and ``client-python`` on
this surface -- the URLs, the request and response field names, the
``claim-shape-holds`` and ``placement-query`` capability strings, and
the refusal vocabulary -- was pinned by ``assert_called_with`` fixtures
on the client side and by handler unit tests on the server side, with
nothing anywhere reading a real message from the peer. Each side's mock
was written from the same understanding that wrote its code, so it
agrees with the code rather than with the peer: a contract can be wrong
in both repositories and green in both (issue 5387).

``cluster_ci_tests`` is the one place a real client talks to a real
cluster, and it does not install a released client -- it builds a wheel
from a ``client-python`` checkout at ``develop``, see "Where the
functional jobs get their code" in ``docs/developer_guide/ci.md`` -- so
a verb is covered here the day it merges, with no release involved.
Every request in this file therefore goes through a client verb, for
the reason ``test_namespace_claims.py`` moved its claim requests onto
the verbs: a name which does not exist in the client is an
``AttributeError`` rather than an answer, and that is the drift worth
catching.

The request and response vocabularies deliberately differ, and that
asymmetry is asserted rather than papered over: a booking *asks* in
``memory`` and ``disk`` and is *answered* in ``memory_mb`` and
``disk_gb``. A test which built its expectations from the response
would never notice if the request half moved.

Why success assertions wait out a full cluster
----------------------------------------------

This file runs concurrently with the rest of the cluster CI suite, on
one cluster, across several stestr workers. Creating a claim, booking a
hold inside one, and asking whether a shape fits are all answered
against capacity this file never reserved and the sibling tests are
free to be holding. A 507 or a ``fits: false`` there is the server being
right about a moment rather than about the cluster, exactly as it is
for an instance create (issue 3907), so every request whose *success*
is asserted waits it out for ``base.CLUSTER_HEADROOM_WAIT``.

Refusals asserted through the claim and hold verbs never retry:
retrying one risks retrying away the very refusal under test. The
create refusals go through ``create_instance()``, which re-raises
everything but a transient 507 at once, so the 409 under test is never
waited out.

What this file deliberately does not assert
-------------------------------------------

* **The ``capacity_held`` 507.** Reaching it means every candidate node
  refusing a create because of room some claim has booked, with no
  candidate genuinely short on any dimension -- which is saturating the
  cluster with bookings. Filling a shared cluster is what
  ``test_saturation.py`` exists for and what every other test in the
  suite is written to tolerate; a second test doing it concurrently
  would make both unreliable. The stage's classification is covered by
  unit tests and by live-MariaDB tests.
* **Displacement.** A hold is displaced when the node it is booked on
  loses its capacity row and no surviving node has room for it, which
  the reconciler acts on in its five-minute pass. Taking a node out of
  service and waiting out a reconcile period belongs in a soak, not in
  a suite every merge waits for. Nothing here reads ``displaced_holds``;
  it is left to unit and live-MariaDB coverage.
* **That the cluster's held counters moved by exactly the booking.**
  ``/admin/resources`` is one view shared by every test running
  concurrently on this cluster, so an exact delta would measure the
  siblings as much as this test. The assertion is that the node a hold
  was booked on reports *at least* the booked room as held, which is
  the direction a regression breaks.
* **The command line.** ``sf-client namespace claim hold book`` and
  ``sf-client placement check`` exist, and their argument parsing and
  output formatting are covered by unit tests in ``client-python``.
  What this file defends is the API surface those commands sit on.
"""

import json
import time
import uuid

from testtools import content

from shakenfist_ci import base
from shakenfist_client import apiclient


# The two capability tokens this surface rides on. A client which cannot
# see one of them must not send the matching request, so an advertised
# token is a promise the cluster keeps rather than a label, and these
# assertions are made against a real root page rather than a fixture.
HOLDS_CAPABILITY = 'claim-shape-holds'
PLACEMENT_CAPABILITY = 'placement-query'

# The shape of every instance created here, and therefore the unit the
# claims and the holds are denominated in. The smallest instance the
# suite uses elsewhere: this file is about bookings, not about capacity,
# and must not depend on how big the CI cluster is.
INSTANCE_CPUS = 1
INSTANCE_MEMORY_MB = 1024
INSTANCE_DISK_GB = 8

# How much room each claim asks for, as a multiple of one instance.
# Twice the shape, deliberately, and not once: a hold counts against its
# claim's limits for its whole life, and the create which consumes it is
# charged the full shape against the same limits as any other create --
# so a claim sized at exactly one shape would make every assertion here
# depend on the claim arithmetic as well as on the booking. That
# arithmetic is test_namespace_claims.py's subject, and this file wants
# to fail for hold reasons only.
CLAIM_HEADROOM_MULTIPLE = 2

# Long enough that no test here races its own claim expiring, short
# enough that a claim leaked by a hard test failure stops holding
# cluster capacity within the hour. The same reasoning, and the same
# number, as test_namespace_claims.py's.
CLAIM_EXPIRY_SECONDS = 3600

# What a claim create answers while the cluster cannot yet promise the
# room: 507 for a full cluster, 503 for accounting not yet started.
CLAIM_TRANSIENT_STATUSES = (503, 507)

# A shape no cluster can host, for the dry run's refusal. Absurd by
# design rather than derived from the cluster's real totals: it is
# refused at cpu_max_per_instance, which is a property of the largest
# node rather than of how busy the cluster is, so the refusal is the
# same on an idle cluster and a full one.
IMPOSSIBLE_CPUS = 1000000000

# The stage cpu_max_per_instance refuses at. Named here rather than
# matched loosely, because the point of the dry run is that a prediction
# and a real refusal are compared label for label: a test which accepted
# any stage would not notice the endpoint inventing one.
IMPOSSIBLE_SHAPE_STAGE = 'cpu_max_per_instance'

# Every field a hold carries, as the operator guide publishes it. A hold
# which grew a field is fine; one which lost a field has broken a client
# reading it, so this is a subset assertion in one direction only.
HOLD_FIELDS = (
    'uuid', 'claim_uuid', 'namespace', 'cpus', 'memory_mb', 'disk_gb',
    'node_uuid', 'displaced_from', 'instance_uuid', 'created_at',
    'updated_at')

# Every instance here is created with no network at all, which is a
# legitimate create and is what test_observational_sweeps.py does. A
# hold books vCPUs, memory and disk and knows nothing about addresses,
# so a network would add an allocation, a wait for it to come up and a
# teardown to every test in this file in exchange for nothing either of
# them asserts.
INSTANCE_NETWORKS = []

# The per-node held counters /admin/resources publishes, which are what
# a client-side model of the ledger has to read before it can tell
# booked room from free room.
HELD_LEDGER_FIELDS = ('cpu_held', 'ram_held_mb', 'disk_held_gb')

# The reason tokens a 409 carries beside its error, one per way a named
# booking cannot be consumed. A client switches on these rather than on
# the prose, so they are matched exactly: a token which changed spelling
# would silently lose a client a case.
REASON_CONSUMED = 'consumed'
REASON_TOO_SMALL = 'too_small'
REASON_NODE_NOT_A_CANDIDATE = 'node_not_a_candidate'

# The pair a refusal carries when the booking it names outlived the
# request: the uuid asked for, and the word that it still stands. They
# travel together and are read as a pair here, because a client which
# got one without the other could not tell "retained" from "released".
# Only the refusals answered once the instance exists carry them -- a
# booking already consumed by someone else is the documented exception,
# and this file asserts both sides of that split.
RETAINED_HOLD_FIELDS = ('hold', 'hold_retained')

# What a booking which cannot be found is answered with, wherever that is
# answered -- the release route and a create which names one. A hold has
# no name, so a reference which is not a uuid reads the same way, and the
# message says neither whose booking it is nor whether the uuid exists at
# all.
HOLD_NOT_FOUND_MESSAGE = 'namespace claim hold not found'

# How long a hold may take to go back to unconsumed once its instance is
# deleted. Bounds an asynchronous delete, not a capacity wait, so it is
# deliberately not CLUSTER_HEADROOM_WAIT.
HOLD_RETURN_WAIT = 300


def _body(e):
    """The JSON object an APIException carries, or the raw text.

    A refusal body is ``{"error": ..., "status": ...}`` plus whatever
    fields this API adds, and the assertions here are frequently on
    those added fields. Always a dict, so callers can ``.get()`` it: a
    body which is not a JSON object (a proxy's HTML, a bare scalar) comes
    back as ``{'unparsed_body': <text>}``, which every field assertion
    fails on while the failure message still prints what arrived.
    """
    text = getattr(e, 'text', None)
    try:
        decoded = json.loads(text)
    except (TypeError, ValueError):
        return {'unparsed_body': text}
    return decoded if isinstance(decoded, dict) else {'unparsed_body': text}


class HoldTestCase(base.BaseNamespacedTestCase):
    """A namespace with a claim, and the hold verbs against it."""

    def setUp(self):
        super().setUp()
        self._created_claims = []
        self.assertTrue(
            self.system_client.check_capability(HOLDS_CAPABILITY),
            'This cluster does not advertise %s, so the shape hold verbs '
            'this suite exercises are not there. The token is advertised '
            'unconditionally by every server which has the holds surface, '
            'so its absence is the surface being gone rather than a cluster '
            'deployed without it.' % HOLDS_CAPABILITY)

    def tearDown(self):
        # Claims are removed here rather than through addCleanup(),
        # because testtools runs cleanups *after* tearDown -- by which
        # point BaseNamespacedTestCase has deleted the namespace and
        # every claim endpoint answers 404 for it. The claim row would
        # then survive, holding cluster_capacity.claimed_* and its
        # holds' booked room against the rest of the suite, until the
        # cluster daemon collected the namespace CLEANER_DELAY (an hour,
        # by default) later. Deleting the claim releases its holds, so
        # this is also how a leaked booking is given back.
        problems = []
        try:
            for claim_uuid in getattr(self, '_created_claims', []):
                # One attempt per claim: a client which predates the verbs
                # (AttributeError), a connection error or a timeout on one
                # claim must not abandon the rest, nor skip the namespace
                # delete below.
                try:
                    self.system_client.delete_namespace_claim(
                        self.namespace, claim_uuid)
                except apiclient.ResourceNotFoundException:
                    pass
                except Exception as e:
                    problems.append(
                        'claim %s: %s: %s' % (claim_uuid, type(e).__name__, e))
        finally:
            super().tearDown()

        if problems:
            self.fail(
                'Claims could not be removed, so they hold cluster capacity '
                'and keep their bookings until they expire: %s'
                % '; '.join(problems))

    def _instance_disk(self, size=INSTANCE_DISK_GB):
        return [{'size': size, 'base': base.CLUSTER_CI_IMAGE, 'type': 'disk'}]

    def _create_claim(self, multiple=CLAIM_HEADROOM_MULTIPLE):
        """A claim for this namespace, waiting out a full cluster.

        Creating a claim is a guarded admission against the
        cluster_capacity singleton, so it needs free cluster capacity at
        that instant -- capacity this file never reserved. A 507 here is
        the moment rather than the cluster, so it is waited out; see the
        module docstring. So is a 503, which a claim create answers for
        'no_cluster_capacity' until the first reconcile pass has made
        the cluster_capacity singleton -- the window a freshly deployed
        cluster is in when this suite starts.
        """
        deadline = time.time() + base.CLUSTER_HEADROOM_WAIT
        while True:
            try:
                claim = self.system_client.create_namespace_claim(
                    self.namespace,
                    limit_cpus=INSTANCE_CPUS * multiple,
                    limit_memory_mb=INSTANCE_MEMORY_MB * multiple,
                    limit_disk_gb=INSTANCE_DISK_GB * multiple,
                    expires_in_seconds=CLAIM_EXPIRY_SECONDS)
                break
            except apiclient.APIException as e:
                if e.status_code not in CLAIM_TRANSIENT_STATUSES:
                    raise
                if (isinstance(e, apiclient.InsufficientResourcesException)
                        and not base._transient_refusal(e)):
                    raise
                if time.time() > deadline:
                    self.fail(
                        'The cluster could not promise a claim of %d cpus, '
                        '%d MB and %d GB in %d seconds, so nothing in this '
                        'test could be booked. The last refusal was %s'
                        % (INSTANCE_CPUS * multiple,
                           INSTANCE_MEMORY_MB * multiple,
                           INSTANCE_DISK_GB * multiple,
                           base.CLUSTER_HEADROOM_WAIT, _body(e)))
                time.sleep(base.CAPACITY_POLL_INTERVAL)

        self.addDetail('claim as created', content.text_content(
            json.dumps(claim, indent=4, sort_keys=True, default=str)))
        self._created_claims.append(claim['uuid'])
        return claim

    def _book_holds(self, claim, shapes, detail='holds as booked'):
        """Book a set of shapes, waiting out a full cluster.

        Booking is all or nothing and is guarded against both the
        claim's own limits and the booked node's ledger, so a set the
        cluster cannot take right now books none of it. On a shared CI
        cluster that is the sibling tests holding the room, so it is
        waited out exactly as a claim create is. A refusal published as
        capacity_held is not waited out: the suite's own bookings are
        small, and a held-room refusal there is worth seeing.
        """
        deadline = time.time() + base.CLUSTER_HEADROOM_WAIT
        while True:
            try:
                holds = self.system_client.book_namespace_claim_holds(
                    self.namespace, claim['uuid'], shapes)
                break
            except apiclient.InsufficientResourcesException as e:
                # A refusal the server does not mark transient is
                # structural, and no wait clears it.
                if not base._transient_refusal(e):
                    raise
                if time.time() > deadline:
                    self.fail(
                        'The cluster could not book %s inside claim %s in %d '
                        'seconds. The last refusal was %s'
                        % (json.dumps(shapes, sort_keys=True), claim['uuid'],
                           base.CLUSTER_HEADROOM_WAIT, _body(e)))
                time.sleep(base.CAPACITY_POLL_INTERVAL)

        self.addDetail(detail, content.text_content(
            json.dumps(holds, indent=4, sort_keys=True, default=str)))
        return holds

    def _list_holds(self, claim):
        holds = self.system_client.get_namespace_claim_holds(
            self.namespace, claim['uuid'])
        self.addDetail('holds as listed', content.text_content(
            json.dumps(holds, indent=4, sort_keys=True, default=str)))
        return holds

    def _hold(self, claim, hold_uuid):
        """One hold, read back through the listing.

        There is no read verb for a single hold -- the sub-resource
        publishes a listing and a release -- so a caller which wants one
        hold reads the claim's list and picks it out. Asserted to be
        there rather than returning None, because every caller of this
        is about to assert on a field of it.
        """
        listing = self._list_holds(claim)
        matched = [h for h in listing if h['uuid'] == hold_uuid]
        self.assertEqual(
            1, len(matched),
            'Expected exactly one hold %s in claim %s, the listing holds %s'
            % (hold_uuid, claim['uuid'],
               json.dumps(listing, sort_keys=True, default=str)))
        return matched[0]

    def _await_hold_instance(self, claim, hold_uuid, expected, why,
                             timeout=HOLD_RETURN_WAIT):
        """Poll a hold until its instance_uuid is expected, then assert it.

        Consumption is written inside the placement transaction, so it is
        already correct by the time a create returns -- but the *return*
        of a hold when its instance is deleted is not: the delete is
        asynchronous, and the hold goes back to unconsumed when the
        instance's room does. Polling costs nothing when the value is
        already right and turns "the assertion ran a second early" into
        a real failure rather than a flake.
        """
        deadline = time.time() + timeout
        while True:
            hold = self._hold(claim, hold_uuid)
            if hold['instance_uuid'] == expected or time.time() > deadline:
                break
            time.sleep(base.CAPACITY_POLL_INTERVAL)

        self.assertEqual(
            expected, hold['instance_uuid'],
            'Hold %s should name %r as its instance %s, but names %r after '
            'polling for up to %d seconds. The whole hold reads %s'
            % (hold_uuid, expected, why, hold['instance_uuid'], timeout,
               json.dumps(hold, sort_keys=True, default=str)))
        return hold

    def _resources(self):
        resources = self.system_client.get_cluster_resources()
        self.addDetail('cluster resources', content.text_content(
            json.dumps(resources, indent=4, sort_keys=True, default=str)))
        return resources

    def _node_ledger(self, node_uuid):
        """One node's entry in the published ledger.

        A node which is not in ``per_node`` is reported with the reason
        ``excluded`` gives for it, rather than as a missing key: the
        summary publishes an entry only for a hypervisor with fresh
        metrics and a reasonable queue, so an absence here is a fact
        about the node and not about the booking.
        """
        resources = self._resources()
        entry = (resources.get('per_node') or {}).get(node_uuid)
        self.assertIsNotNone(
            entry,
            'Node %s holds a booking but /admin/resources publishes no '
            'per_node entry for it. It is excluded for %s'
            % (node_uuid,
               json.dumps((resources.get('excluded') or {}).get(node_uuid),
                          sort_keys=True, default=str)))
        return entry


class TestShapeHolds(HoldTestCase):
    """Booking, consuming and releasing room on a real cluster."""

    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'holds'
        super().__init__(*args, **kwargs)

    def test_hold_lifecycle_and_consuming_create(self):
        """Book a hold, consume it with a create, and give it back.

        The case issue 5387 asks for, end to end and through the real
        client verbs: book, list, create into the booking, delete the
        instance, release the booking. Everything asserted here is a
        value which crosses between this repository and client-python,
        and none of it was read from a real peer message before.
        """
        claim = self._create_claim()

        # A claim which has booked nothing lists nothing, and that is an
        # empty list rather than a 404: the claim exists and holds
        # nothing, which is a different fact from a claim which is not
        # there. Asserted rather than assumed, because every count below
        # is a delta from here.
        self.assertEqual(
            [], self._list_holds(claim),
            'A claim which has never booked anything listed holds')

        # The request vocabulary, which is not the response vocabulary:
        # a booking asks in memory and disk and is answered in memory_mb
        # and disk_gb. Writing the request from the response's words is
        # the mistake this asymmetry invites, and a 400 naming an
        # unknown key is what it earns.
        booked = self._book_holds(claim, [{
            'cpus': INSTANCE_CPUS,
            'memory': INSTANCE_MEMORY_MB,
            'disk': INSTANCE_DISK_GB,
            'count': 1,
        }])
        self.assertEqual(
            1, len(booked),
            'A booking of one shape with a count of one returned %s'
            % json.dumps(booked, sort_keys=True, default=str))

        hold = booked[0]
        for field in HOLD_FIELDS:
            self.assertIn(
                field, hold,
                'A booked hold does not carry %s, which a client reading '
                'the booking needs. The hold reads %s'
                % (field, json.dumps(hold, sort_keys=True, default=str)))

        # The response half of the asymmetry, against the request above.
        self.assertEqual(
            (INSTANCE_CPUS, INSTANCE_MEMORY_MB, INSTANCE_DISK_GB),
            (hold['cpus'], hold['memory_mb'], hold['disk_gb']),
            'The hold was not booked for the shape which was asked for. '
            'Asked for cpus/memory/disk and answered in '
            'cpus/memory_mb/disk_gb; the hold reads %s'
            % json.dumps(hold, sort_keys=True, default=str))
        self.assertEqual(
            self.namespace, hold['namespace'],
            'A hold booked inside this namespace\'s claim is recorded '
            'against another namespace: %s'
            % json.dumps(hold, sort_keys=True, default=str))
        self.assertEqual(claim['uuid'], hold['claim_uuid'])
        self.assertNotEqual(
            '', hold['node_uuid'],
            'A hold booked on no node defends nothing, so a booking which '
            'succeeded must name the node it was booked on: %s'
            % json.dumps(hold, sort_keys=True, default=str))
        self.assertEqual(
            '', hold['instance_uuid'],
            'A hold nothing has consumed yet names an instance: %s'
            % json.dumps(hold, sort_keys=True, default=str))
        self.assertEqual(
            '', hold['displaced_from'],
            'A hold booked on a node was reported as displaced from one: %s'
            % json.dumps(hold, sort_keys=True, default=str))

        # The listing and the booking describe the same booking. Both
        # are read because they are separate handlers: the booking
        # answers what it wrote and the listing answers what is stored,
        # and a client polls the second after sending the first. The
        # timestamps are left out of the comparison -- they are the two
        # fields a read-back is allowed to render differently, and the
        # identity of the record does not rest on them.
        listed = self._hold(claim, hold['uuid'])
        identity = [f for f in HOLD_FIELDS if not f.endswith('_at')]
        self.assertEqual(
            {f: hold[f] for f in identity},
            {f: listed[f] for f in identity},
            'The hold the booking returned and the hold the listing '
            'returns are not the same record')

        # The booked room is visible in the published ledger, which is
        # what a client-side model of capacity has to read before it can
        # tell booked room from free room. Asserted as a floor and not
        # as an equality: the node may be carrying other bookings, and
        # a floor is the direction a regression breaks in anyway.
        ledger = self._node_ledger(hold['node_uuid'])
        for field in HELD_LEDGER_FIELDS:
            self.assertIn(
                field, ledger,
                'The ledger entry for node %s does not publish %s, so a '
                'client cannot see that room is booked there. The entry '
                'reads %s'
                % (hold['node_uuid'], field,
                   json.dumps(ledger, sort_keys=True, default=str)))
        self.assertGreaterEqual(
            ledger['cpu_held'], hold['cpus'],
            'Node %s carries a booking of %d cpus but reports %d held'
            % (hold['node_uuid'], hold['cpus'], ledger['cpu_held']))
        self.assertGreaterEqual(
            ledger['ram_held_mb'], hold['memory_mb'],
            'Node %s carries a booking of %d MB but reports %d held'
            % (hold['node_uuid'], hold['memory_mb'], ledger['ram_held_mb']))
        self.assertGreaterEqual(
            ledger['disk_held_gb'], hold['disk_gb'],
            'Node %s carries a booking of %d GB but reports %d held'
            % (hold['node_uuid'], hold['disk_gb'], ledger['disk_held_gb']))

        # A create which names the hold is placed on the booked node or
        # not at all. This is the parameter the whole surface exists for
        # and the one no functional test sent before.
        inst = self.create_instance(
            'held', INSTANCE_CPUS, INSTANCE_MEMORY_MB,
            INSTANCE_NETWORKS, self._instance_disk(), None, None,
            hold=hold['uuid'])
        self.addDetail('held instance', content.text_content(
            json.dumps(inst, indent=4, sort_keys=True, default=str)))
        # Created, not booted. The placement record -- which is what
        # carries the node and what consumption is written against -- is
        # written by the create, so waiting for the guest agent would
        # buy this test nothing and would cost it a boot.
        self._await_instance_create(inst['uuid'])

        inst = self.test_client.get_instance(inst['uuid'])
        self.assertEqual(
            hold['node_uuid'], inst['node'],
            'A create which named hold %s was placed on %s instead of the '
            'node the hold is booked on, %s. Naming a hold places on its '
            'node or not at all -- there is no fallback.'
            % (hold['uuid'], inst['node'], hold['node_uuid']))

        consumed = self._await_hold_instance(
            claim, hold['uuid'], inst['uuid'],
            'now that a create has consumed it')
        self.assertEqual(
            hold['node_uuid'], consumed['node_uuid'],
            'Consuming a hold moved it to another node: %s'
            % json.dumps(consumed, sort_keys=True, default=str))

        # A booking an instance already uses cannot be consumed twice,
        # and the refusal names which of the hold refusals it is. A
        # client switches on that token, so it is matched exactly. Not
        # retried: this refusal is the assertion.
        try:
            self.create_instance(
                'second-held', INSTANCE_CPUS, INSTANCE_MEMORY_MB,
                INSTANCE_NETWORKS, self._instance_disk(), None, None,
                hold=hold['uuid'])
            self.fail(
                'A second create named hold %s, which instance %s already '
                'consumes, and was not refused'
                % (hold['uuid'], inst['uuid']))
        except apiclient.ResourceStateConflictException as e:
            body = _body(e)
            self.assertEqual(
                REASON_CONSUMED, (body or {}).get('reason'),
                'A create naming a consumed hold was refused with %s, which '
                'does not say the booking is already spent'
                % json.dumps(body, sort_keys=True, default=str))
            # The retained-hold fields are absent here, where the
            # node_not_a_candidate refusal below carries them. A booking
            # another create has already consumed is precisely the one
            # which did not survive for this caller, so naming it as
            # retained would be the single case where that field lies --
            # see "The retained hold fields" in
            # docs/operator_guide/capacity_refusals.md. Both keys are
            # asserted because they travel as a pair.
            for field in RETAINED_HOLD_FIELDS:
                self.assertNotIn(
                    field, body or {},
                    'A refusal which cannot honestly say the booking was '
                    'kept for this caller published %s anyway: %s'
                    % (field, json.dumps(body, sort_keys=True, default=str)))

        # What that refusal does not say, the booking itself does, and
        # this is the assertion the missing field would have been making:
        # being refused neither released the booking nor took it off the
        # instance which is using it.
        self.assertEqual(
            inst['uuid'], self._hold(claim, hold['uuid'])['instance_uuid'],
            'A second create, refused for naming a booking instance %s '
            'already consumes, released that booking or moved it to '
            'another instance' % inst['uuid'])

        # Deleting the held instance returns its room to the hold rather
        # than to the cluster, so a delete-and-recreate does not lose the
        # slot. This is the invariant the whole ledger arithmetic rests
        # on and the only place a functional test can see it.
        self.test_client.delete_instance(inst['uuid'])
        self._await_instance_deleted(inst['uuid'])
        returned = self._await_hold_instance(
            claim, hold['uuid'], '',
            'now that the instance which consumed it has been deleted')
        self.assertEqual(
            hold['node_uuid'], returned['node_uuid'],
            'A hold returned by an instance delete came back on another '
            'node: %s' % json.dumps(returned, sort_keys=True, default=str))

        # Release answers with the hold as it was immediately before,
        # which is how a holder knows what it gave back.
        released = self.system_client.release_namespace_claim_hold(
            self.namespace, claim['uuid'], hold['uuid'])
        self.addDetail('hold as released', content.text_content(
            json.dumps(released, indent=4, sort_keys=True, default=str)))
        self.assertEqual(
            hold['uuid'], released['uuid'],
            'Releasing hold %s answered with hold %s'
            % (hold['uuid'], released['uuid']))
        self.assertEqual(
            [], self._list_holds(claim),
            'The claim still lists holds after its only one was released')

        # A repeat release reads as a missing hold, as a repeat delete
        # does everywhere else in this API.
        self.assertRaises(
            apiclient.ResourceNotFoundException,
            self.system_client.release_namespace_claim_hold,
            self.namespace, claim['uuid'], hold['uuid'])


class TestShapeHoldRefusals(HoldTestCase):
    """The refusals a create which names a hold can be given."""

    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'holdrefuse'
        super().__init__(*args, **kwargs)

    def _hypervisors(self):
        """The nodes the ledger says are schedulable, as uuids.

        Read from ``per_node`` rather than from the node roster: a
        roster does not shrink when a node goes quiet, and what the
        tests below need is a node a create could actually be forced
        onto.
        """
        return sorted(self._resources().get('per_node') or {})

    def test_an_unknown_hold_is_not_found(self):
        """An unknown hold uuid is a 404 which says nothing else.

        The body says neither whose booking it is nor whether the uuid
        exists at all, which is the whole of the disclosure decision on
        this surface.
        """
        claim = self._create_claim()
        stranger = str(uuid.uuid4())

        self.assertRaises(
            apiclient.ResourceNotFoundException,
            self.system_client.release_namespace_claim_hold,
            self.namespace, claim['uuid'], stranger)

        try:
            self.create_instance(
                'stranger-hold', INSTANCE_CPUS, INSTANCE_MEMORY_MB,
                INSTANCE_NETWORKS, self._instance_disk(), None, None,
                hold=stranger)
            self.fail(
                'A create named hold %s, which is not a hold of this '
                'namespace\'s claim, and was not refused' % stranger)
        except apiclient.ResourceNotFoundException as e:
            body = _body(e)
            self.assertEqual(
                HOLD_NOT_FOUND_MESSAGE, (body or {}).get('error'),
                'A create naming an unknown hold was refused with %s'
                % json.dumps(body, sort_keys=True, default=str))
            self.assertNotIn(
                self.namespace, json.dumps(body, default=str),
                'The refusal for an unknown hold names a namespace, which '
                'is a disclosure this surface deliberately does not make: %s'
                % json.dumps(body, sort_keys=True, default=str))

    def test_an_instance_larger_than_its_hold_is_refused(self):
        """A create must fit inside the booking it names, on every axis.

        Refused before anything is created -- the question is asked of
        the booking's own row and the request's shape -- so the booking
        is still there afterwards and the claim was never charged.
        """
        claim = self._create_claim()
        hold = self._book_holds(claim, [{
            'cpus': INSTANCE_CPUS,
            'memory': INSTANCE_MEMORY_MB,
            'disk': INSTANCE_DISK_GB,
        }])[0]

        try:
            self.create_instance(
                'too-big', INSTANCE_CPUS + 1, INSTANCE_MEMORY_MB,
                INSTANCE_NETWORKS, self._instance_disk(), None, None,
                hold=hold['uuid'])
            self.fail(
                'A create for %d cpus named hold %s, which books %d, and '
                'was not refused'
                % (INSTANCE_CPUS + 1, hold['uuid'], hold['cpus']))
        except apiclient.ResourceStateConflictException as e:
            body = _body(e)
            self.assertEqual(
                REASON_TOO_SMALL, (body or {}).get('reason'),
                'A create larger than the hold it named was refused with %s'
                % json.dumps(body, sort_keys=True, default=str))

        # Nothing on the refusal path releases or consumes a booking.
        still_held = self._hold(claim, hold['uuid'])
        self.assertEqual(
            '', still_held['instance_uuid'],
            'A refused create consumed the hold it was refused for: %s'
            % json.dumps(still_held, sort_keys=True, default=str))
        self.assertEqual(hold['node_uuid'], still_held['node_uuid'])

    def test_a_hold_on_a_node_the_create_cannot_use_is_refused(self):
        """Forcing a create away from its booking is a durable conflict.

        A hold promises a shape on a node, so a create which cannot be
        placed on that node cannot be honoured -- and the walk must not
        quietly place it somewhere else instead. ``force_placement``
        onto a different node is the one way to produce that refusal
        without waiting for a node to go out of service, because it
        narrows the candidate list to a node the booking is not on.

        The refusal is a 409 and not a transient 507 because no wait
        makes the forced node into the booked one. That split is the
        contract a client switches on, and asserting the 409 arm is
        asserting that the stage lookup did not classify an absence as
        a momentary shortage.
        """
        hypervisors = self._hypervisors()
        if len(hypervisors) < 2:
            self.skipTest(
                'This deployment publishes %d schedulable node(s), so there '
                'is no second node to force a create onto and the booked '
                'node cannot be made a non-candidate. The single-machine '
                'lane is expected to report this; a multi-node lane doing '
                'so is a cluster which lost its members.' % len(hypervisors))

        claim = self._create_claim()
        hold = self._book_holds(claim, [{
            'cpus': INSTANCE_CPUS,
            'memory': INSTANCE_MEMORY_MB,
            'disk': INSTANCE_DISK_GB,
        }])[0]

        # Chosen with room for the create: a node which is full empties
        # the candidate list before the hold is looked at, and the answer
        # is a 507 which waits out rather than the 409 under test.
        other = self._hypervisor_with_room(
            1, INSTANCE_CPUS, INSTANCE_MEMORY_MB, self._instance_disk(),
            exclude=[{'uuid': hold['node_uuid']}])
        if other is None:
            self.skipTest(
                'No node other than %s has room for a %d cpu, %d MB '
                'instance right now, so a create cannot be forced away '
                'from the booked node without being refused for capacity '
                'first.' % (hold['node_uuid'], INSTANCE_CPUS,
                            INSTANCE_MEMORY_MB))
        forced = other['name']

        try:
            self.create_instance(
                'forced-away', INSTANCE_CPUS, INSTANCE_MEMORY_MB,
                INSTANCE_NETWORKS, self._instance_disk(), None, None,
                hold=hold['uuid'], force_placement=forced)
            self.fail(
                'A create forced onto %s named hold %s, which is booked on '
                '%s, and was placed anyway'
                % (forced, hold['uuid'], hold['node_uuid']))
        except apiclient.ResourceStateConflictException as e:
            body = _body(e)
            self.assertEqual(
                REASON_NODE_NOT_A_CANDIDATE, (body or {}).get('reason'),
                'A create forced away from its booked node was refused '
                'with %s' % json.dumps(body, sort_keys=True, default=str))
            self.assertEqual(
                hold['uuid'], (body or {}).get('hold'),
                'The refusal does not name the hold which was asked for: %s'
                % json.dumps(body, sort_keys=True, default=str))
            self.assertTrue(
                (body or {}).get('hold_retained'),
                'The refusal does not say the booking still stands, which '
                'is the second question a refused holder asks: %s'
                % json.dumps(body, sort_keys=True, default=str))

        self.assertEqual(
            '', self._hold(claim, hold['uuid'])['instance_uuid'],
            'A create refused for being forced away from its booked node '
            'consumed the booking anyway')


class TestPlacementDryRun(base.BaseNamespacedTestCase):
    """POST /placement, against a real cluster.

    A query writes nothing, reserves nothing and publishes no events of
    its own, and its answer is advisory by construction -- which is why
    a set which does not fit is a 200 carrying ``fits: false`` and not a
    507. A client's error handling has to be able to tell "the cluster
    is full" from "the query failed", and that distinction is only
    observable against a real server.
    """

    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'dryrun'
        super().__init__(*args, **kwargs)

    def test_capability_is_advertised(self):
        """Both tokens this surface rides on, read off a real root page.

        ``check_capability()`` is the client's only feature-detection
        channel, and each verb on this surface raises
        ``IncapableException`` before the request leaves the client
        when its token is missing. Both are advertised unconditionally,
        so an absence here is the surface being gone rather than a
        cluster deployed without it -- and a token advertised with
        nothing behind it is the defect the claims surface already met
        once.
        """
        for token in (PLACEMENT_CAPABILITY, HOLDS_CAPABILITY):
            self.assertTrue(
                self.test_client.check_capability(token),
                'This cluster does not advertise %s, so every client on '
                'this surface degrades to having no such feature' % token)

    def _check_placement_awaiting_headroom(self, shapes):
        """The dry run's answer, retried while it says the shapes do not fit."""
        deadline = time.time() + base.CLUSTER_HEADROOM_WAIT
        while True:
            answer = self.system_client.check_placement(shapes)
            if answer.get('fits') or time.time() > deadline:
                return answer
            time.sleep(base.CAPACITY_POLL_INTERVAL)

    def test_a_shape_which_fits_is_answered_fits_true(self):
        """A query the cluster can satisfy, and what an admin is told.

        Retried while the answer is false, because a small shape not
        fitting on a shared CI cluster is the sibling tests holding the
        room rather than a defect -- the same reasoning, and the same
        wait, that an instance create's 507 gets.
        """
        shapes = [{'cpus': INSTANCE_CPUS, 'memory': INSTANCE_MEMORY_MB,
                   'disk': INSTANCE_DISK_GB}]

        answer = self._check_placement_awaiting_headroom(shapes)
        self.addDetail('placement answer', content.text_content(
            json.dumps(answer, indent=4, sort_keys=True, default=str)))
        self.assertTrue(
            answer.get('fits'),
            'The cluster did not find room for one %d cpu, %d MB, %d GB '
            'instance in %d seconds. The last answer was %s'
            % (INSTANCE_CPUS, INSTANCE_MEMORY_MB, INSTANCE_DISK_GB,
               base.CLUSTER_HEADROOM_WAIT,
               json.dumps(answer, sort_keys=True, default=str)))

        # The per-node half of the answer is administrative, and this
        # caller is an administrator. The chosen node is the head of the
        # candidate list rather than absent from it, which is what makes
        # the rest of the list fallbacks rather than alternatives.
        self.assertIn(
            'shapes', answer,
            'An administrator was not told which node each shape would '
            'land on: %s' % json.dumps(answer, sort_keys=True, default=str))
        # One entry per expanded shape, in expanded order.
        self.assertEqual(
            sum(shape.get('count', 1) for shape in shapes),
            len(answer['shapes']))
        for placed in answer['shapes']:
            self.assertEqual(
                placed['node'], placed['candidates'][0],
                'The node a shape would be placed on is not the head of '
                'its candidate list: %s'
                % json.dumps(placed, sort_keys=True, default=str))

        # A tenant is told the verdict and not the topology. Asserted
        # with the namespace's own client, because that is literally
        # what a tenant sees.
        tenant = self.test_client.check_placement(shapes)
        self.addDetail('tenant placement answer', content.text_content(
            json.dumps(tenant, indent=4, sort_keys=True, default=str)))
        self.assertNotIn(
            'shapes', tenant,
            'A non-administrator was told which hypervisors exist and how '
            'much room each has: %s'
            % json.dumps(tenant, sort_keys=True, default=str))

    def test_a_shape_which_cannot_fit_is_a_successful_refusal(self):
        """A set which does not fit is a 200, with the stage which refused.

        Not retried, and it cannot usefully be: ``cpu_max_per_instance``
        is a property of the largest node rather than of how busy the
        cluster is, so this answer is the same on an idle cluster and a
        full one. The stage is matched exactly, because the whole point
        of publishing it is that a prediction and a real refusal are
        compared label for label.
        """
        impossible = {'cpus': IMPOSSIBLE_CPUS, 'memory': INSTANCE_MEMORY_MB,
                      'disk': INSTANCE_DISK_GB}
        small = {'cpus': INSTANCE_CPUS, 'memory': INSTANCE_MEMORY_MB,
                 'disk': INSTANCE_DISK_GB}

        # The stage is asked of the impossible shape alone: in a set the
        # walk charges each shape before the next, so on a cluster the
        # siblings have filled, the small shape can be the one refused.
        answer = self.system_client.check_placement([impossible])
        self.addDetail('placement refusal', content.text_content(
            json.dumps(answer, indent=4, sort_keys=True, default=str)))
        self.assertFalse(
            answer.get('fits'),
            'The cluster claims it can host a %d cpu instance: %s'
            % (IMPOSSIBLE_CPUS,
               json.dumps(answer, sort_keys=True, default=str)))
        self.assertEqual(
            IMPOSSIBLE_SHAPE_STAGE, answer.get('stage'),
            'A request for more vCPUs than any node has was refused at a '
            'stage other than %s: %s'
            % (IMPOSSIBLE_SHAPE_STAGE,
               json.dumps(answer, sort_keys=True, default=str)))

        # The index is asked of a set. A full cluster can refuse the small
        # shape first (index 0, a different stage), which is the cluster
        # being busy rather than the index being wrong.
        answer = self.system_client.check_placement([small, impossible])
        self.addDetail('placement set refusal', content.text_content(
            json.dumps(answer, indent=4, sort_keys=True, default=str)))
        self.assertFalse(answer.get('fits'), json.dumps(answer, default=str))
        if answer.get('stage') == IMPOSSIBLE_SHAPE_STAGE:
            self.assertEqual(
                1, answer.get('shape'),
                'The refusal does not name which shape of the set did not '
                'fit (the second, after one which does), which a caller '
                'asking about several cannot act on: %s'
                % json.dumps(answer, sort_keys=True, default=str))
        self.assertNotIn(
            'shapes', answer,
            'Placement is all or nothing, so a set which does not fit has '
            'no partial answer: %s'
            % json.dumps(answer, sort_keys=True, default=str))

    def test_a_query_creates_nothing(self):
        """Asking leaves no instance behind.

        The weakest of the three "writes nothing" promises and the only
        one a functional test can make on its own: the capacity counters
        and the event log are shared with every test running
        concurrently on this cluster, so a before-and-after on either
        would measure the siblings. What this namespace owns is its own
        instance list.
        """
        shapes = [{'cpus': INSTANCE_CPUS, 'memory': INSTANCE_MEMORY_MB,
                   'disk': INSTANCE_DISK_GB, 'count': 2}]
        self.test_client.check_placement(shapes)
        self.test_client.check_placement(shapes)

        self.assertEqual(
            [], list(self.test_client.get_instances(all=True)),
            'A placement query created an instance')
