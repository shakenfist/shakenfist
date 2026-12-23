# Copyright 2026 Michael Still and contributors
#
# A native Shaken Fist ansible module for managing a namespace's capacity
# claim. Shaped on sf_namespace.py, and like it it talks to the REST API
# through the shakenfist_client SDK rather than shelling out to sf-client.
#
# The server permits one *active* claim per namespace and refuses a second
# create outright, so "create it or re-date the one that is there" is the
# entire contract this module implements.
from __future__ import annotations

import collections
import time

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.shakenfist.shakenfist.plugins.module_utils.sf_connection import check_connection
from ansible_collections.shakenfist.shakenfist.plugins.module_utils.sf_connection import connection_argument_spec
from ansible_collections.shakenfist.shakenfist.plugins.module_utils.sf_connection import make_client

from shakenfist_client import apiclient


DOCUMENTATION = r'''
---
module: sf_claim
short_description: Manage a Shaken Fist namespace capacity claim.
requirements:
  - >-
    shakenfist-client on the ansible control node, new enough to carry the
    namespace claim verbs, and for C(shapes) the claim hold verbs. The user
    guide section "Shaken Fist client versions" says which release carries
    which. The module names the verb it could not find, rather than raising
    an AttributeError at the first call.
  - >-
    For C(shapes), a cluster which advertises the C(claim-shape-holds)
    capability. That is a separate requirement from the client's: a current
    client against an older cluster has the verbs and the cluster has
    nowhere to send them. The task fails naming the capability, and
    RV(log) says what the run had already done to the claim.
description:
  - Idempotently ensure a namespace holds a capacity claim of a given size,
    or holds none at all.
  - A capacity claim reserves aggregate cluster capacity for a namespace, so
    that placements the namespace makes later are drawn from capacity the
    cluster has already promised it rather than won from whatever is free at
    the time. The intended user is a play which reconciles a standing fleet
    of instances and wants that fleet's footprint to survive a retire and
    rebuild of the instances themselves.
  - The server permits only one B(active) claim per namespace and refuses a
    second creation, so there is no separate "update" state. With
    O(state=present) the module creates the claim when the namespace holds
    no active one, and re-dates the existing claim (adjusting its limits if
    they differ) when it does.
  - >-
    Idempotence. The module reports C(changed) when it created a claim, when
    any of the three limits differed from the claim on the server, or when a
    re-date actually moved the claim's expiry. A re-date alone is therefore
    reported as a change, because it is one: the claim now holds cluster
    capacity for longer than it did, and an admission decision somewhere else
    on the cluster depends on that. The test is made against the server's own
    C(expires_at) before and after the write, so it never compares the
    control node's clock against the cluster's. A play which renews on a
    schedule and does not want the renewal in its change count should set
    C(changed_when) on the task, or set O(renew_within_seconds) so that the
    module re-dates only a claim which is actually near its expiry.
  - >-
    Shape holds. A claim reserves aggregate capacity, which says how much a
    namespace may hold and not that any one node can host an instance of a
    given size. O(shapes) books that second promise: each shape asks the
    cluster to place it as a create would be placed and to hold the room it
    landed on. The holds are reconciled like the limits are, so a run which
    asks for the shapes already booked writes nothing, and this module is
    the one place where creating a claim and booking inside it compose into
    a single declarative task - a half done create-then-book is repaired by
    the next run rather than left for somebody to clean up by hand.
  - >-
    A lapsed claim. The server refuses to re-date a claim which is no longer
    active, and says to delete it and create a new one. This module does
    that, in that order - it creates the replacement first and only then
    removes the lapsed rows, so a capacity refusal leaves the namespace
    exactly as it found it. An expired claim holds no cluster capacity, so
    nothing is released by the removal and nothing is lost by the failure.
    Restoring coverage is the whole point of running the play, and failing
    instead would leave the fleet uncovered until somebody noticed.
  - >-
    Lapsed rows are reaped beside an active claim as well, so that a
    namespace which expired and was recreated out of band does not
    accumulate them. That reaping is deliberately B(not) reported as a
    change: an expired claim holds no cluster capacity and no admission
    decision anywhere depends on it, so removing the row alters nothing an
    operator can observe about the namespace's coverage. It is recorded in
    RV(log).
  - >-
    What a failure leaves behind. A refusal happens before anything is
    written, so it leaves the namespace exactly as it was found. The one
    exception is a failure while reaping lapsed rows, which happens after
    the claim itself was created or re-dated: the task fails, RV(meta)
    carries the claim that was written, and the lapsed rows are still
    there. They hold no capacity and the next run reaps them.
  - >-
    Capacity refusals. Creating or growing a claim is a guarded admission
    against the cluster, so the cluster may refuse it with HTTP 507 when
    there is not enough capacity to promise. That is an answer about the
    cluster and not a fault in this module: the task fails, RV(refusal)
    carries the status code and the server's per-dimension detail, and a
    play which can proceed without the claim should rescue it explicitly. A
    HTTP 503 means the cluster capacity accounting is not ready yet or the
    claim row was contended, and is worth retrying with C(until).
  - >-
    Removal is not symmetric with creation. O(state=absent) hands the
    reserved capacity straight back to the general pool, which takes effect
    immediately, while getting it back is a fresh admission decision which a
    busy cluster may refuse. Deleting a standing claim is therefore easy to
    do and may not be possible to undo.
options:
  namespace:
    description:
      - The namespace the claim covers.
      - This is not the namespace the module authenticates as. Claim
        management requires cluster administrator rights, so the caller is
        normally C(system) acting on somebody else's namespace.
    required: true
    type: str
  limit_cpus:
    description:
      - The number of vCPUs this namespace may hold at once. Required when
        O(state=present).
    required: false
    type: int
  limit_memory_mb:
    description:
      - The instance memory, in megabytes, this namespace may hold at once.
        Required when O(state=present).
    required: false
    type: int
  limit_disk_gb:
    description:
      - The instance disk, in gigabytes, this namespace may hold at once.
        Required when O(state=present).
    required: false
    type: int
  shapes:
    description:
      - The instance shapes this claim should hold room for. Each shape
        books one hold per instance it describes, and a hold is room on a
        particular node - the node the scheduler would have chosen for a
        create of that shape - so that a later create of it has somewhere
        to go which no other placement can take first.
      - >-
        Omitted, the claim's holds are not managed at all and this module
        neither books nor releases one, nor even reads them. An explicit
        empty list is a managed set with nothing in it, and releases every
        hold the claim has, consumed ones included: the room under a
        running instance is then no longer booked for it, and a rebuild of
        that instance competes for room like any other create. The two are
        deliberately different because the cost is not symmetric: a play
        which never mentioned shapes must not destroy booked capacity,
        while somebody who wrote an empty list has said what they want.
      - >-
        Idempotence. The comparison is made over a multiset of
        (vCPUs, memory, disk) rather than a list, so the order the server
        lists holds in does not matter and two of one shape is not one of
        it. O(shapes[].count) is expanded before the comparison, because
        the server books one hold per instance rather than one per shape.
        A run which asks for the shapes already booked writes nothing and
        reports no change.
      - >-
        A consumed hold still fills its slot. The server keeps listing a
        hold an instance has taken, and returns it to unconsumed when that
        instance is released, so the room stays booked for the shape across
        a retire and rebuild of the fleet - which is what a standing claim
        is for. Treating a consumed hold as absent would book a second one
        after every create which used one.
      - >-
        A displaced hold does not. A hold whose node left the cluster is
        booked on no node and defends nothing, although it still counts
        against the claim's own limits, and the server never re-books it -
        the holder does, which is this module. So such a hold is released
        and a replacement booked, in that order, because the room it still
        owes the claim is room the replacement would otherwise be refused.
      - >-
        Surplus holds are given back unconsumed first, and newest first
        within that. Releasing a consumed hold would take away the booking
        which holds that room again once its instance is retired, and the
        newest-first rule is the one the server's own claim shrink follows:
        the bookings a holder has had longest are the ones it is most
        likely to be relying on.
      - >-
        There is no affinity key, and the asymmetry with a placement query
        is deliberate. The server refuses an affinity document on a
        booking, because a hold is booked on a node rather than against a
        rule and the affinity a create is filtered against is its own,
        evaluated when it consumes the hold.
      - Ignored when O(state=absent), which deletes the claim and hands
        back everything it booked in the same transaction.
    required: false
    type: list
    elements: dict
    suboptions:
      cpus:
        description: The number of vCPUs one instance of this shape needs.
        required: true
        type: int
      memory:
        description:
          - The memory one instance of this shape needs, in megabytes. The
            unit O(limit_memory_mb) uses, so that a shape and a limit are
            denominated the same way in one task.
        required: true
        type: int
      disk:
        description:
          - The disk one instance of this shape needs, in gigabytes,
            already summed. Omitted, the shape asks for no disk, which the
            cluster books without complaint.
        required: false
        type: int
      count:
        description:
          - How many instances of this shape to hold room for. Each is
            placed in its own right and sees the ones before it already
            sitting on their nodes, so a count of three asks for room for
            three. A run books everything it is short of in one request,
            and the cluster refuses a request for more than 64 holds
            outright rather than booking part of it, so keep the expanded
            total of a task's shapes at 64 or fewer.
        required: false
        default: 1
        type: int
  expires_in_seconds:
    description:
      - How long the claim should cover placements for, in seconds from now.
        Required when O(state=present), and must be positive.
      - >-
        A duration rather than a timestamp, and deliberately so: the expiry
        is computed from the cluster's clock, which is the only clock the
        expiry sweep ever compares against. Every run re-dates the claim to
        exactly this far in the future, which can shorten a claim as well as
        extend one.
    required: false
    type: int
  renew_within_seconds:
    description:
      - Re-date the claim only when it has less than this long left to run.
        Must be positive when it is set, and is ignored when
        O(state=absent).
      - >-
        When this is not set, which is the default, every O(state=present)
        run re-dates the claim. That is what a play which reconciles on a
        schedule wants: every run is another chance to re-date before the
        claim lapses, so a weekly play against a thirty day expiry has four
        of them.
      - >-
        Set it when the play would rather converge than renew. With a
        window set, a run which finds the limits already correct and the
        claim further from its expiry than the window writes nothing and
        reports no change, and check mode says the same. The remaining life
        is the server's own C(expires_at) against the control node's clock,
        which is the only comparison in this module spanning two clocks and
        is deliberately a coarse one: skew moves the moment the renewal
        happens and decides nothing else, and in particular never decides
        what is reported as changed. Choose a window comfortably larger
        than both the play's cadence and any plausible skew.
    required: false
    type: int
  state:
    description: Whether the namespace should hold a claim or not.
    required: false
    default: present
    choices: [present, absent]
    type: str
  api_url:
    description:
      - Base URL of the Shaken Fist API (for example
        C(http://sf-1:13000)). This, O(auth_namespace) and O(key) are all
        supplied together or not at all, and supplying only some of them is
        an error. When all three are omitted the module auto-discovers
        credentials from the environment and
        C(sfrc)/C(~/.shakenfist)/C(/etc/sf/shakenfist.json) exactly like the
        C(sf-client) CLI.
    required: false
    type: str
  auth_namespace:
    description:
      - The namespace to authenticate as, which is not O(namespace). Claim
        management is administrator only, so this is normally C(system). See
        O(api_url).
    required: false
    type: str
  key:
    description: The authentication key for O(auth_namespace). See O(api_url).
    required: false
    type: str
    no_log: true
author:
  - Michael Still and contributors
'''

EXAMPLES = r'''
- name: Hold a standing claim for a static runner fleet
  shakenfist.shakenfist.sf_claim:
    namespace: static-runners
    limit_cpus: 32
    limit_memory_mb: 65536
    limit_disk_gb: 1200
    expires_in_seconds: 2592000
    state: present
  register: result

- name: Renew the claim without counting the renewal as a change
  shakenfist.shakenfist.sf_claim:
    namespace: static-runners
    limit_cpus: 32
    limit_memory_mb: 65536
    limit_disk_gb: 1200
    expires_in_seconds: 2592000
  changed_when: false

- name: Hold a claim, and room on real nodes for the fleet inside it
  shakenfist.shakenfist.sf_claim:
    namespace: static-runners
    limit_cpus: 32
    limit_memory_mb: 65536
    limit_disk_gb: 1200
    expires_in_seconds: 2592000
    shapes:
      - cpus: 4
        memory: 8192
        disk: 200
        count: 6
      - cpus: 2
        memory: 4096
        disk: 50

- name: Give the booked room back without giving up the claim
  shakenfist.shakenfist.sf_claim:
    namespace: static-runners
    limit_cpus: 32
    limit_memory_mb: 65536
    limit_disk_gb: 1200
    expires_in_seconds: 2592000
    shapes: []

- name: Renew the claim only once it is inside its last week
  shakenfist.shakenfist.sf_claim:
    namespace: static-runners
    limit_cpus: 32
    limit_memory_mb: 65536
    limit_disk_gb: 1200
    expires_in_seconds: 2592000
    renew_within_seconds: 604800

- name: Give the reserved capacity back to the cluster
  shakenfist.shakenfist.sf_claim:
    namespace: static-runners
    state: absent
'''

RETURN = r'''
changed:
  description:
    - Whether the module created, resized or re-dated a claim, or booked
      or released any of its shape holds.
  returned: always
  type: bool
failed:
  description: Whether the module failed.
  returned: always
  type: bool
meta:
  description:
    - The claim object as returned by the API, when available. It is also
      returned when the claim itself was written and a later step failed -
      booking or releasing its shape holds, or reaping a lapsed row - so
      that the failure does not hide the half of the operation which
      succeeded.
  returned: success, and on a failure after the claim itself was written
  type: dict
refusal:
  description:
    - The status code and body of an API refusal, when the server refused
      the request. A C(status_code) of 507 means the cluster does not have
      the capacity to promise the claim; 503 means the request should be
      retried; 409 means the request conflicts with the claim which is
      already there.
  returned: on an API failure
  type: dict
log:
  description: A list of human readable progress messages, for debugging.
  returned: always
  type: list
  elements: str
'''


# The coverage state of a claim which is actually covering placements.
# Coverage is not the object's existence state and the two are deliberately
# separate on the wire, so both are checked below rather than either being
# read as the other.
COVERAGE_ACTIVE = 'active'

LIMIT_FIELDS = ('limit_cpus', 'limit_memory_mb', 'limit_disk_gb')

# The client SDK verbs this module calls. The control node's client may be
# older than the module, and a verb it lacks is an AttributeError traceback
# rather than an answer, so _require_claim_verbs() probes the client which
# was actually built. The hold verbs are newer than the claim verbs and are
# needed only by a play which manages shapes, so they are a separate set: a
# client which carries only the claim verbs must still run every play which
# does not.
CLAIM_VERBS = ('get_namespace_claims', 'create_namespace_claim',
               'update_namespace_claim', 'delete_namespace_claim')
HOLD_VERBS = ('get_namespace_claim_holds', 'book_namespace_claim_holds',
              'release_namespace_claim_hold')

# What every hold verb says when the cluster does not advertise
# claim-shape-holds. The client raises IncapableException before the request
# leaves the control node, and that exception is not an APIException, so no
# `except apiclient.APIException` clause catches it: each hold call site
# names it separately, because that is where it is raised. An uncaught one
# is a traceback which loses the log this module has accumulated, and that
# log is the only account of what the run already did to the claim.
HOLDS_UNSUPPORTED = (
    'This cluster does not support capacity claim shape holds (the '
    'claim-shape-holds capability is missing). Upgrade the cluster, or '
    'remove shapes from this task')


def _manages_holds(module):
    """Whether this run reads, books or releases any shape hold.

    An omitted shapes leaves the holds alone, and state=absent ignores
    shapes because deleting the claim hands its holds back with it.
    """
    return (module.params['state'] == 'present' and
            module.params.get('shapes') is not None)


def _require_claim_verbs(client, module, log):
    """Fail clearly when the installed client SDK lacks a verb this run needs.

    An AttributeError traceback names the attribute and nothing an operator
    can act on, so name the missing verb and the fix instead. The check is
    against the client which was actually built, so it starts passing on its
    own once the client does carry the verbs, with no version comparison to
    keep right.
    """
    needed = CLAIM_VERBS + (HOLD_VERBS if _manages_holds(module) else ())
    missing = [verb for verb in needed
               if not callable(getattr(client, verb, None))]
    if not missing:
        return

    module.fail_json(
        msg='The installed shakenfist-client does not have the namespace '
            'claim verbs this task needs (missing: %s). Install a client '
            'which carries them on the ansible control node, for example: '
            'pip install '
            'git+https://github.com/shakenfist/client-python@develop'
            % ', '.join(missing),
        meta=None, log=log)


def _live_claims(claims):
    """The claims which still exist, whatever their coverage state.

    The claims listing deliberately returns expired claims as well as active
    ones, because an expired claim still has a row and is the only thing
    which explains a namespace that stopped being charged for what it holds.
    A deleted claim is not interesting to either branch below, so it is
    dropped here rather than at each use.
    """
    return [c for c in claims or [] if c.get('state') != 'deleted']


def _partition_claims(claims):
    """Split a namespace's claims into the active one and the rest.

    Two creates racing for one namespace can both pass the server's
    existing-claim probe, so a namespace can legitimately hold more than one
    active claim. Admission draws down the lowest uuid, so that is the one
    re-dated here; the others are reported rather than touched, because
    deleting a claim which is holding capacity is not a thing to do as a
    side effect of a renewal.
    """
    active = sorted(
        [c for c in claims if c.get('coverage_state') == COVERAGE_ACTIVE],
        key=lambda c: str(c.get('uuid')))
    inactive = [c for c in claims if c.get('coverage_state') != COVERAGE_ACTIVE]

    if not active:
        return None, [], inactive
    return active[0], active[1:], inactive


def _limit_differences(claim, module):
    """The requested limits which do not match the claim on the server."""
    differences = {}
    for field in LIMIT_FIELDS:
        if claim.get(field) != module.params[field]:
            differences[field] = module.params[field]
    return differences


def _shape_slot(cpus, memory_mb, disk_gb):
    """One instance's worth of room, as the tuple the comparison is made over.

    What a booking asks for and what a hold reports are not spelled the
    same: a request says cpus, memory and disk, and the hold it books reads
    back as cpus, memory_mb and disk_gb. A request may also leave disk out
    altogether, which asks for a disk of zero and books a hold which says
    zero. So both sides are canonicalised here, into one tuple in the
    claim's own units of megabytes and gigabytes. Comparing either
    spelling directly against the other would report a difference on every
    run and re-book every hold on every run.

    cpus and memory are required of a shape and so are read strictly; a
    missing disk is the one omission which has a meaning of its own.
    """
    return (int(cpus), int(memory_mb), int(disk_gb or 0))


def _requested_slots(shapes):
    """The requested shapes as a multiset of slots.

    count is expanded into that many entries, because the server books one
    hold per instance a shape describes rather than one per shape: each is
    placed in its own right, so a count of three asks for room for three.

    Counted rather than listed, and that is the whole of the design: two of
    one shape is not one of it, and the server is under no obligation to
    list holds in the order they were booked, so an ordered comparison
    would report a difference the cluster does not have.
    """
    wanted = collections.Counter()
    for shape in shapes:
        count = shape.get('count')
        wanted[_shape_slot(shape['cpus'], shape['memory'],
                           shape.get('disk'))] += (
            1 if count is None else int(count))
    return wanted


def _hold_slot(hold):
    """The room one booked hold holds, as a slot."""
    return _shape_slot(hold.get('cpus'), hold.get('memory_mb'),
                       hold.get('disk_gb'))


def _hold_is_displaced(hold):
    """Whether this hold is booked on no node, and so defends nothing.

    The node it was booked on left the cluster, and the server moved the
    booking to a surviving node if one had the room and otherwise left it
    charged to nothing, recording where it came from. It still counts
    against its claim's limits, and the server deliberately never re-books
    it: the holder decides where to ask for the room again.
    """
    return not hold.get('node_uuid')


def _release_order(hold):
    """The order surplus holds are given back in: unconsumed, then newest.

    An unconsumed hold goes first. Releasing a consumed one does not
    disturb the instance drawing on it, but it takes away the booking which
    would hold that room again once the instance is retired, which is the
    reason a standing claim books shapes at all.

    The newest of the rest goes next, which is the rule the server's own
    claim shrink follows when it has to choose: the bookings a holder has
    had longest are the ones it is most likely to be relying on.
    """
    return (1 if hold.get('instance_uuid') else 0,
            -float(hold.get('created_at') or 0), str(hold.get('uuid')))


def _plan_holds(shapes, holds):
    """What to release and what to book so a claim holds room for shapes.

    The comparison is between two multisets of slots and nothing else: the
    shapes the play asked for, with count expanded, against the holds the
    claim actually has. Only the surplus is released and only the deficit
    is booked, so a run which asks for what is already booked does nothing.

    A displaced hold does not fill its slot. It defends no node, the server
    will never re-book it, and it still counts against the claim's limits,
    so it is released and its slot falls to the deficit to be booked again.
    Only an unconsumed booking is ever displaced, so this never gives back
    room an instance is drawing on.

    The deficit is grouped back into counts rather than sent as one shape
    each, which is the same request in fewer words and is how the booking
    is denominated in the play that asked for it.
    """
    wanted = _requested_slots(shapes)

    booked = collections.defaultdict(list)
    release = []
    for hold in holds or []:
        if _hold_is_displaced(hold):
            release.append(hold)
            continue
        booked[_hold_slot(hold)].append(hold)

    for slot, held in booked.items():
        surplus = len(held) - wanted.get(slot, 0)
        if surplus > 0:
            release.extend(sorted(held, key=_release_order)[:surplus])

    book = []
    for slot in sorted(wanted):
        deficit = wanted[slot] - len(booked.get(slot, []))
        if deficit > 0:
            cpus, memory_mb, disk_gb = slot
            book.append({'cpus': cpus, 'memory': memory_mb, 'disk': disk_gb,
                         'count': deficit})

    return {'release': release, 'book': book}


def _renewal_is_due(claim, module, log):
    """Whether this run should re-date the claim.

    Without renew_within_seconds every run re-dates, which is the default
    because it is what a scheduled reconcile wants: each run is another
    chance to re-date before the claim lapses.

    With a window set the claim is left alone while it has more than that
    long to run, so a repeat run and a check mode run both converge. The
    remaining life is the server's own expires_at against the control
    node's clock. That is the only comparison in this module which spans
    two clocks and it is deliberately a coarse one: skew moves the moment
    the renewal happens by the amount of the skew and decides nothing else.
    In particular it never decides what is reported as changed, which stays
    a comparison of two of the server's own timestamps.
    """
    window = module.params.get('renew_within_seconds')
    if not window:
        return True

    expires_at = claim.get('expires_at')
    if expires_at is None:
        # The server did not say when this claim expires, so there is
        # nothing for the window to be measured against. Re-date, which is
        # what this module does when there is no window at all.
        log.append('Claim %s has no expiry to measure the renewal window '
                   'against, re-dating' % claim.get('uuid'))
        return True

    remaining = expires_at - time.time()
    log.append(
        'Claim %s has about %d seconds left against a %d second renewal '
        'window' % (claim.get('uuid'), remaining, window))
    return remaining <= window


def _fail_api(module, log, message, e, meta=None):
    # An API refusal is an answer, not a crash, and the play needs enough of
    # it to tell a capacity refusal from a malformed request. sf_api.error()
    # carries the per-dimension detail of a capacity refusal in the response
    # body, so the body goes back to the play rather than only the summary.
    #
    # meta is the claim this module wrote before the failure, when there is
    # one. A reap which fails after a successful create or re-date must not
    # hide the claim it wrote from the play.
    module.fail_json(
        msg='%s: %s' % (message, e.message), meta=meta, log=log,
        refusal={'status_code': e.status_code, 'text': e.text})


def _fail_incapable(module, log, message, e, meta=None):
    # The client refused to send a request this cluster cannot answer, so
    # there is no reply to report: RV(refusal) is absent rather than filled
    # with a status code nobody returned, because a play which rescues on a
    # status code must not read an invented one as a capacity refusal.
    #
    # meta is the claim this module wrote before the failure, as
    # _fail_api()'s is: the create path books after it creates, so a run
    # refused here may still have written the claim.
    module.fail_json(msg='%s: %s' % (message, e), meta=meta, log=log)


def _create_claim(client, module, log):
    try:
        # By keyword: the SDK lives in another repository and these are
        # four mutually type-compatible integers, so a reordering there
        # would silently mis-assign limits rather than raising.
        return client.create_namespace_claim(
            module.params['namespace'],
            limit_cpus=module.params['limit_cpus'],
            limit_memory_mb=module.params['limit_memory_mb'],
            limit_disk_gb=module.params['limit_disk_gb'],
            expires_in_seconds=module.params['expires_in_seconds'])
    except apiclient.InsufficientResourcesException as e:
        _fail_api(
            module, log,
            'The cluster refused this claim, it does not have the capacity '
            'to promise it', e)
    except apiclient.APIException as e:
        _fail_api(module, log, 'Creating the namespace claim failed', e)


def _delete_claims(client, module, log, claims, description, meta=None):
    # meta is the claim this run wrote, when it wrote one, so that a reap
    # which fails still hands the play the claim which succeeded.
    for c in claims:
        log.append('Deleting %s claim %s' % (description, c.get('uuid')))
        try:
            client.delete_namespace_claim(
                module.params['namespace'], c['uuid'])
        except apiclient.ResourceNotFoundException:
            log.append('Claim %s was already gone' % c.get('uuid'))
        except apiclient.APIException as e:
            _fail_api(module, log, 'Deleting namespace claim %s failed'
                      % c.get('uuid'), e, meta=meta)


def _claim_holds(client, module, log, claim):
    try:
        return client.get_namespace_claim_holds(
            module.params['namespace'], claim['uuid'])
    except apiclient.IncapableException as e:
        # The first hold verb any managed run reaches, so this is the
        # message an operator on an older cluster normally sees.
        _fail_incapable(
            module, log,
            '%s, so the shape holds of claim %s cannot be read'
            % (HOLDS_UNSUPPORTED, claim.get('uuid')), e, meta=claim)
    except apiclient.APIException as e:
        _fail_api(module, log, 'Listing the shape holds of claim %s failed'
                  % claim.get('uuid'), e, meta=claim)


def _hold_plan(client, module, log, claim):
    """What this run has to do to a claim's shape holds.

    An absent shapes means the holds are not managed, and that is answered
    without a round trip: the module does not read them and will not touch
    them. An explicit empty list is a managed set with nothing in it, and
    reconciles to no holds at all.
    """
    shapes = module.params.get('shapes')
    if shapes is None:
        return {'release': [], 'book': []}

    plan = _plan_holds(shapes, _claim_holds(client, module, log, claim))
    if plan['release'] or plan['book']:
        log.append(
            'Claim %s holds differ: releasing %d and booking %d'
            % (claim.get('uuid'), len(plan['release']),
               sum(shape['count'] for shape in plan['book'])))
    return plan


def _apply_hold_plan(client, module, log, claim, plan):
    """Release and book until the claim holds room for exactly shapes.

    Releases first, and that order is load bearing: a hold counts against
    its claim's limits whether or not it is booked on a node, so booking
    the replacement for a displaced hold before giving that hold back asks
    the claim for room it is already owed, and is refused.

    Booking is one request for the whole deficit because the server books a
    set all or nothing: a set the cluster cannot take books none of it,
    which is what a reconcile wants. Returns whether anything moved.
    """
    namespace = module.params['namespace']

    for hold in plan['release']:
        log.append('Releasing shape hold %s' % hold.get('uuid'))
        try:
            client.release_namespace_claim_hold(
                namespace, claim['uuid'], hold['uuid'])
        except apiclient.ResourceNotFoundException:
            # Already gone, which is what was asked for. A repeat release
            # reads as a missing hold everywhere in this API, exactly as a
            # repeat delete does.
            log.append('Shape hold %s was already gone' % hold.get('uuid'))
        except apiclient.IncapableException as e:
            _fail_incapable(
                module, log,
                '%s, so shape hold %s cannot be released'
                % (HOLDS_UNSUPPORTED, hold.get('uuid')), e, meta=claim)
        except apiclient.APIException as e:
            _fail_api(module, log, 'Releasing shape hold %s failed'
                      % hold.get('uuid'), e, meta=claim)

    if plan['book']:
        try:
            booked = client.book_namespace_claim_holds(
                namespace, claim['uuid'], plan['book'])
        except apiclient.IncapableException as e:
            _fail_incapable(
                module, log,
                '%s, so no room can be booked inside claim %s'
                % (HOLDS_UNSUPPORTED, claim.get('uuid')), e, meta=claim)
        except apiclient.InsufficientResourcesException as e:
            _fail_api(
                module, log,
                'The cluster refused to book room for these shapes, either '
                'the claim does not have the room left inside its limits or '
                'no node in the cluster can host one of them', e, meta=claim)
        except apiclient.ResourceStateConflictException as e:
            _fail_api(
                module, log,
                'The cluster refused to book inside claim %s, it is no '
                'longer active' % claim.get('uuid'), e, meta=claim)
        except apiclient.APIException as e:
            _fail_api(module, log, 'Booking shape holds inside claim %s '
                      'failed' % claim.get('uuid'), e, meta=claim)
        log.append('Booked %d shape hold(s) inside claim %s'
                   % (len(booked or []), claim.get('uuid')))

    return bool(plan['release'] or plan['book'])


def _redate_claim(client, module, log, active, differences):
    """Write the claim's expiry, and any limit which differs.

    Only the limits which actually differ are named in the field mask, so
    an unchanged dimension is not re-asserted and cannot race a resize
    somebody else is making. The expiry is always named: re-dating is the
    reason this task is in the play.
    """
    try:
        return client.update_namespace_claim(
            module.params['namespace'], active['uuid'],
            expires_in_seconds=module.params['expires_in_seconds'],
            **differences)
    except apiclient.InsufficientResourcesException as e:
        _fail_api(
            module, log,
            'The cluster refused to grow this claim, it does not have the '
            'capacity to promise it', e)
    except apiclient.ResourceStateConflictException as e:
        # The server answers 409 for a shrink below what the namespace is
        # already using, and for a claim which stopped being active between
        # the listing above and this write. Both are the caller's to fix
        # and neither is a fault in the cluster, so say which they are
        # rather than reporting a bare failure. The wording follows
        # CLAIM_REFUSAL_MESSAGE in the server's external_api/auth.py.
        _fail_api(
            module, log,
            'The cluster refused this change to claim %s: a claim cannot be '
            'shrunk below what it is already using, and a claim which is no '
            'longer active cannot be changed (delete it and create a new '
            'one)' % active['uuid'], e)
    except apiclient.APIException as e:
        _fail_api(module, log, 'Updating namespace claim %s failed'
                  % active['uuid'], e)


def _ensure_present(client, module, log):
    namespace = module.params['namespace']

    try:
        claims = _live_claims(client.get_namespace_claims(namespace))
    except apiclient.ResourceNotFoundException:
        module.fail_json(
            msg='Namespace %s does not exist, so it cannot hold a claim'
                % namespace, meta=None, log=log)
    except apiclient.APIException as e:
        _fail_api(module, log, 'Listing the claims of namespace %s failed'
                  % namespace, e)

    active, extra_active, inactive = _partition_claims(claims)
    for c in extra_active:
        log.append(
            'Namespace holds more than one active claim, leaving %s alone'
            % c.get('uuid'))

    if not active:
        if inactive:
            # The server refuses to re-date a claim which is not active and
            # says to replace it. Create first and reap afterwards: the
            # create is the half which can be refused, and an expired claim
            # holds no capacity, so this ordering means a refusal leaves the
            # namespace exactly as it was found.
            log.append('Namespace holds %d lapsed claim(s) and no active '
                       'claim, replacing' % len(inactive))
        else:
            log.append('Namespace holds no claim')

        if module.check_mode:
            module.exit_json(changed=True, meta=None, log=log)

        c = _create_claim(client, module, log)
        # Create then book, which is the composition a declarative task can
        # make and a single command cannot: booking is its own transaction,
        # so a create which books nothing is not a half written claim but a
        # claim with no holds yet, and the next run of this task books
        # them. Before the reap for the same reason the create is: a
        # booking is a capacity decision the cluster can refuse, and a
        # lapsed row holds no capacity, so a refusal here leaves behind
        # only rows the next run reaps.
        _apply_hold_plan(
            client, module, log, c, _hold_plan(client, module, log, c))
        _delete_claims(client, module, log, inactive, 'lapsed', meta=c)
        module.exit_json(changed=True, meta=c, log=log)

    differences = _limit_differences(active, module)
    if differences:
        log.append('Claim %s limits differ: %s' % (active.get('uuid'), differences))

    plan = _hold_plan(client, module, log, active)
    holds_differ = bool(plan['release'] or plan['book'])

    # Short circuited, so the renewal window is only measured when the
    # limits have not already decided that the claim is written: a write
    # always names the expiry, so a resize re-dates whether the window
    # asked for one or not. A hold difference deliberately does not force
    # the write, because holds are booked inside the claim rather than
    # written onto it, and a play which set a window asked for its claim to
    # be left alone until it nears its expiry.
    write_claim = bool(differences) or _renewal_is_due(active, module, log)

    if not write_claim and not holds_differ:
        # There is nothing to write: the limits match, the holds match, and
        # the claim is further from its expiry than the renewal window the
        # play asked for. Lapsed rows are still worth reaping, and reaping
        # is not a change, so this run converges.
        log.append('Claim %s needs nothing' % active.get('uuid'))
        if not module.check_mode:
            _delete_claims(client, module, log, inactive, 'lapsed', meta=active)
        module.exit_json(changed=False, meta=active, log=log)

    if module.check_mode:
        # Something differs: a limit, the holds, or a due re-date. Check
        # mode reports a hold difference without booking it, and reports
        # the re-date it cannot perform as a change, because performing it
        # would be one. There is no way to know whether the server's clock
        # has moved without asking it to move the expiry, and guessing from
        # the control node's clock is exactly the comparison this module
        # avoids making. A play which wants check mode to converge sets
        # renew_within_seconds, which is answered above without writing
        # anything.
        module.exit_json(changed=True, meta=active, log=log)

    updated = active
    redated = False
    if write_claim:
        updated = _redate_claim(client, module, log, active, differences)

        # Both timestamps came from the cluster, so this asks whether the
        # claim moved and not whether two clocks agree.
        redated = updated.get('expires_at') != active.get('expires_at')
        if redated:
            log.append('Claim %s expiry moved to %s'
                       % (active.get('uuid'), updated.get('expires_at')))

        # A shrink below the sum of the claim's holds makes the server
        # release holds, newest first, until the claim fits. The plan was
        # read before that, so it would release holds already gone and
        # book a deficit measured against them, finishing short of shapes.
        # A limit the server did not report cannot be ruled out as a shrink.
        if any(active.get(field) is None or wanted < active[field]
               for field, wanted in differences.items()):
            plan = _hold_plan(client, module, log, updated)

    # After the claim itself, because a booking draws on the limits a grow
    # may have just raised, and inside a claim this run has confirmed is
    # still active.
    holds_changed = _apply_hold_plan(client, module, log, updated, plan)

    # Reap here as well as on the create path, so that lapsed rows beside an
    # active claim do not accumulate until somebody removes them by hand.
    # Not a change: an expired claim holds no cluster capacity, so removing
    # it alters nothing the namespace's coverage depends on.
    _delete_claims(client, module, log, inactive, 'lapsed', meta=updated)

    module.exit_json(changed=bool(differences) or redated or holds_changed,
                     meta=updated, log=log)


def _ensure_absent(client, module, log):
    namespace = module.params['namespace']

    try:
        claims = _live_claims(client.get_namespace_claims(namespace))
    except apiclient.ResourceNotFoundException:
        log.append('Namespace did not exist')
        module.exit_json(changed=False, meta=None, log=log)
    except apiclient.APIException as e:
        _fail_api(module, log, 'Listing the claims of namespace %s failed'
                  % namespace, e)

    if not claims:
        log.append('Namespace holds no claim')
        module.exit_json(changed=False, meta=None, log=log)

    if module.check_mode:
        module.exit_json(changed=True, meta=None, log=log)

    _delete_claims(client, module, log, claims, 'existing')
    module.exit_json(changed=True, meta=None, log=log)


def run_module():
    argument_spec = {
        'namespace': {'required': True, 'type': 'str'},
        'limit_cpus': {'required': False, 'type': 'int'},
        'limit_memory_mb': {'required': False, 'type': 'int'},
        'limit_disk_gb': {'required': False, 'type': 'int'},
        # Not required_if for state=present, unlike the three limits: an
        # omitted shapes means the claim's holds are not managed, which a
        # play covering only aggregate capacity wants, and is a different
        # instruction from the empty list which releases them all.
        #
        # disk and disk_spec are alternatives on the wire. Only disk is
        # taken here, because a play which has already written a claim's
        # limits in gigabytes has the total to hand, and offering both
        # would mean deciding which of them a hold reported in gigabytes
        # matches.
        'shapes': {
            'required': False,
            'type': 'list',
            'elements': 'dict',
            'options': {
                'cpus': {'required': True, 'type': 'int'},
                'memory': {'required': True, 'type': 'int'},
                'disk': {'required': False, 'type': 'int'},
                'count': {'required': False, 'type': 'int', 'default': 1},
            },
        },
        'expires_in_seconds': {'required': False, 'type': 'int'},
        'renew_within_seconds': {'required': False, 'type': 'int'},
        'state': {
            'default': 'present',
            'choices': ['present', 'absent'],
            'type': 'str',
        },
    }
    # The identity is auth_namespace because namespace already names the
    # namespace the claim covers.
    argument_spec.update(connection_argument_spec(identity_param='auth_namespace'))

    module = AnsibleModule(
        argument_spec=argument_spec, supports_check_mode=True,
        required_if=[
            ('state', 'present',
             ['limit_cpus', 'limit_memory_mb', 'limit_disk_gb',
              'expires_in_seconds'])
        ])

    # Before anything branches. Every other exit from run_module() -- an
    # argument check, a check mode return -- happens after this, so a play
    # that names a cluster half way cannot be told it would have succeeded.
    check_connection(module, identity_param='auth_namespace')

    log = []

    state = module.params['state']
    if state == 'present' and module.params['expires_in_seconds'] < 1:
        # The server requires a positive duration. Say so here rather than
        # spending a round trip to be told, because a zero or negative
        # expiry in a play is a typo and not a decision.
        module.fail_json(
            msg='expires_in_seconds must be positive', meta=None, log=log)

    renew_within = module.params['renew_within_seconds']
    if state == 'present' and renew_within is not None and renew_within < 1:
        # A negative window would silently mean "never renew", which is the
        # opposite of what somebody setting it wants.
        module.fail_json(
            msg='renew_within_seconds must be positive when it is set',
            meta=None, log=log)

    if state == 'present':
        for index, shape in enumerate(module.params['shapes'] or []):
            count = shape.get('count')
            if count is not None and count < 1:
                # Checked here rather than at the server, because this one
                # is arithmetic the module does itself: a shape asked for
                # zero times contributes nothing to the comparison while
                # reading in the play like a shape somebody wanted, and a
                # negative count would cancel out a shape beside it.
                module.fail_json(
                    msg='shapes[%d]: count must be at least 1' % index,
                    meta=None, log=log)

    client = make_client(module, identity_param='auth_namespace')
    _require_claim_verbs(client, module, log)

    if state == 'present':
        _ensure_present(client, module, log)
    else:
        _ensure_absent(client, module, log)


def main():
    run_module()


if __name__ == '__main__':
    main()
