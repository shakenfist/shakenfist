# Copyright 2019 Michael Still
# Please note: instances are a "compositional" baseobject type, which means
# part of their role is to combine foundational baseobjects into something more
# useful.
import base64
import copy
import io
import json
import os
import pathlib
import random
import shutil
import socket
import time
import xml.etree.ElementTree as ET
from xml.sax import saxutils
from collections import defaultdict
from contextlib import contextmanager
from functools import partial
from uuid import UUID
from uuid import uuid4

import jinja2
import pycdlib
from shakenfist_utilities import logs  # noreorder

from shakenfist import artifact
from shakenfist import baseobject
from shakenfist import blob
from shakenfist import constants
from shakenfist import locks
from shakenfist import mariadb
from shakenfist.schema.instance_attributes import InstanceAttributesData
from shakenfist.schema.instance_data import InstanceData
from shakenfist.schema.operations.artifact_fetch_op \
    import create_and_enqueue as afo_create_and_enqueue
from shakenfist.schema.operations.artifact_fetch_op \
    import model_tasks as afo_tasks
from shakenfist.schema.operations.baseclusteroperation import dependency
from shakenfist.schema.operations.baseclusteroperation import PRIORITY
from shakenfist.schema.operations.node_inst_op \
    import create_and_enqueue as nio_create_and_enqueue
from shakenfist.schema.operations.node_inst_op \
    import model_tasks as nio_tasks
from shakenfist.schema.operations.node_inst_snap_op \
    import create_and_enqueue as niso_create_and_enqueue
from shakenfist.schema.operations.node_inst_snap_op \
    import snapshot as niso_snapshot
from shakenfist.schema.operations.node_inst_snap_op \
    import model_tasks as niso_tasks
from shakenfist.daemons import daemon
from shakenfist import eventlog
from shakenfist.eventlog import add_event_multi
from shakenfist import exceptions
from shakenfist.network import network
from shakenfist.network import interface
from shakenfist.operations.agentoperation import AgentOperation
from shakenfist.operations.agentoperation import AgentOperations
from shakenfist.operations.agentoperation \
    import instance_filter as agent_instance_filter
from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.baseobject import DatabaseBackedObjectWithOperations as dbowo
from shakenfist.baseobject import DatabaseBackedObjectIterator as dbo_iter
from shakenfist.config import config
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.constants import EVENT_TYPE_MUTATE
from shakenfist.constants import EVENT_TYPE_STATUS
from shakenfist.schema.object_filter import ObjectFilterCriteria
from shakenfist.schema.object_reference import references_to_grouped_dict
from shakenfist.schema.object_types import ObjectType
from shakenfist.operations.baseoperation import BaseClusterOperation as bco
from shakenfist.util import exceptions as util_exceptions
from shakenfist.util import general as util_general
from shakenfist.util import image as util_image
from shakenfist.util import libvirt as util_libvirt


LOG, _ = logs.setup(__name__)

# How many times power_on() tries to start a domain before giving up.
POWER_ON_ATTEMPTS = 5

# Bounds on one vsock CID allocation, which runs inside a cluster-wide
# lock. The pool is four billion values wide, so a genuine collision is
# vanishingly rare and neither bound is reached by contention. They are
# here for the database outage: is_vsock_cid_in_use() answers True
# whenever it could not read the database, deliberately, so during an
# outage every draw comes back "in use" and an unbounded loop spins at
# full speed for the length of the outage while holding a lock every
# other allocation in the cluster needs (issue 5208). The deadline is the
# bound that matters on the gRPC transport, where one failed read can
# spend a whole retry budget and so a draw count on its own could outlive
# the lock's lease.
VSOCK_CID_ALLOCATION_DRAWS = 10
VSOCK_CID_ALLOCATION_TIMEOUT = 20

# What agent_state must read for each power_state in which the guest's
# vCPUs are not executing, and so in which nothing the agent said can
# still be true. record_observed_agent_state() reconciles the sidechannel
# monitor's writes against this. 'crashed' has no entry: there is no
# agent state for it, and with no panic device and on_crash=restart in
# libvirt.tmpl the state is unreachable anyway (issue 4307).
AGENT_STATE_WHEN_NOT_RUNNING = {
    'paused': constants.AGENT_INSTANCE_PAUSED,
    'off': constants.AGENT_INSTANCE_OFF,
}


def _get_defaulted_disk_bus(disk):
    bus = disk.get('bus')
    if bus:
        return bus
    return config.DISK_BUS


LETTERS = 'abcdefghijklmnopqrstuvwxyz'
NUMBERS = '0123456789'


def _get_disk_device(bus, index):
    bases = {
        'sata': ('sd', LETTERS),
        'scsi': ('sd', LETTERS),
        'usb': ('sd', LETTERS),
        'virtio': ('vd', LETTERS),
        'nvme': ('nvme', NUMBERS),
    }
    if bus not in bases:
        raise exceptions.InstanceBadDiskSpecification(f'Unknown bus {bus}')
    prefix, index_scheme = bases.get(bus)
    return f'{prefix}{index_scheme[index]}'


def _get_defaulted_disk_type(disk):
    kind = disk.get('type')
    if kind:
        return kind
    return 'disk'


# When a domain has a bus='scsi' disk and declares no SCSI controller of its
# own, libvirt adds its default one, which on x86 is the LSI Logic
# lsi53c895a. OVMF has no driver for that controller, so a UEFI guest finds
# no block device behind it, tries the network instead, and lands in the EFI
# shell with "map: No mapping found" (issue 4579). OVMF does ship a
# virtio-scsi driver, so a UEFI domain names that controller explicitly.
UEFI_SCSI_CONTROLLER_MODEL = 'virtio-scsi'


def _get_scsi_controller_model(devices, uefi):
    """The SCSI controller model a domain declares, or None to leave it to libvirt.

    BIOS domains deliberately keep libvirt's default: SeaBIOS has an LSI
    driver, so they boot from bus='scsi' today, and appliance images which
    ask for LSI Logic ship only that driver. A domain with no SCSI disk
    needs no SCSI controller at all.
    """
    if not uefi:
        return None
    for d in devices or []:
        if d.get('bus') == 'scsi':
            return UEFI_SCSI_CONTROLLER_MODEL
    return None


def _safe_int_cast(i):
    if i:
        return int(i)
    return i


def _xml_attribute_escape(value):
    # Caller-supplied values rendered into a quoted attribute of the
    # libvirt domain XML must not be able to close that attribute and
    # write further elements into the domain definition (issue #4242).
    # The API publishes a pattern for the model values
    # (api_base.DEVICE_MODEL_PATTERN), but a schema check is rolled
    # back by API_VALIDATION_MODE=warn/off, so this escaping is the
    # guard which holds at every mode. Both quote styles are escaped
    # because libvirt.tmpl quotes attributes with ' and
    # hot_plug_interface() with ".
    return saxutils.escape(str(value), {"'": '&apos;', '"': '&quot;'})


# OVMF firmware as (code, vars) pairs, most preferred first. A code image
# only works with VARS (and so an NVRAM file) of the same flash size, so
# the two are never chosen independently. Debian 12 and Ubuntu 22.04 ship
# both sizes; Debian 13 and Ubuntu 24.04 ship only the 4 MB pair, which is
# why hard-coding the 2 MB paths broke every UEFI instance on them (issue
# 4329).
OVMF_DIR = '/usr/share/OVMF'
OVMF_FIRMWARE = {
    False: [('OVMF_CODE_4M.fd', 'OVMF_VARS_4M.fd'),
            ('OVMF_CODE.fd', 'OVMF_VARS.fd')],
    True: [('OVMF_CODE_4M.secboot.fd', 'OVMF_VARS_4M.ms.fd'),
           ('OVMF_CODE.secboot.fd', 'OVMF_VARS.ms.fd')],
}


def select_ovmf_firmware(secure_boot, nvram_path, ovmf_dir=None):
    """Choose the OVMF code and VARS images for a UEFI instance.

    Returns a (code_path, vars_path) tuple. If the instance already has
    an NVRAM file -- from an earlier boot, or copied from an
    nvram_template blob -- its size fixes the flash size, and the pair
    whose VARS image matches it is chosen. Otherwise the most preferred
    installed pair is chosen. Raises UEFIFirmwareUnavailable, naming what
    was looked for, when nothing usable is installed.
    """
    ovmf_dir = ovmf_dir or OVMF_DIR
    pairs = [(os.path.join(ovmf_dir, code), os.path.join(ovmf_dir, nvvars))
             for code, nvvars in OVMF_FIRMWARE[bool(secure_boot)]]
    installed = [(code, nvvars) for code, nvvars in pairs
                 if os.path.exists(code) and os.path.exists(nvvars)]
    if not installed:
        looked_for = ', '.join(f'{code} with {nvvars}' for code, nvvars in pairs)
        raise exceptions.UEFIFirmwareUnavailable(
            f'No OVMF firmware installed; looked for {looked_for}')

    if not os.path.exists(nvram_path):
        return installed[0]

    nvram_size = os.path.getsize(nvram_path)
    for code, nvvars in installed:
        if os.path.getsize(nvvars) == nvram_size:
            return code, nvvars

    sizes = ', '.join(f'{nvvars} is {os.path.getsize(nvvars)} bytes'
                      for _, nvvars in installed)
    raise exceptions.UEFIFirmwareUnavailable(
        f'NVRAM {nvram_path} is {nvram_size} bytes, which matches no '
        f'installed OVMF firmware ({sizes})')


class ConnectedVSockChannel():
    def __init__(self, channel, cid, port, log):
        self.channel = channel
        self.cid = cid
        self.port = port
        self.log = log.with_fields({
            'channel': channel,
            'cid': cid,
            'port': port
        })
        self.sock = None

    def __enter__(self):
        self.sock = socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM)
        self.sock.connect((self.cid, self.port))
        self.log.debug(f'Connected to vsock with socket {self.sock}')
        return self

    def __exit__(self, exc_type, exc_value, exc_tb):
        self.log.debug(f'Disconnected from vsock channel {self.channel}')
        self.sock.close()


def map_weighted_affinity(spec):
    """Map a weighted affinity specification onto the binary form.

    Positive weights become prefer_with_tag, negative become
    prefer_without_tag, and zero maps to nothing -- which is what it
    already meant, since a zero contribution never changed a score.

    The magnitude is discarded. A caller choosing 100 rather than 1 was
    choosing a multiplier on a neighbour count they cannot predict, so
    the two were never comparable to each other or to anything else.
    What survives is a quantity that is defined: how many matching
    neighbours a node has.

    That makes the mapping order preserving whenever every weight in a
    specification shares a magnitude -- with uniform magnitude M the
    weighted score is exactly M times the binary score for every
    candidate -- which includes every single-tag specification. With
    mixed magnitudes it demonstrably is not, and that divergence is
    intended rather than an unstated exception.
    """
    prefer_with = []
    prefer_without = []
    for tag, weight in (spec or {}).items():
        try:
            weight = int(weight)
        except (TypeError, ValueError, OverflowError):
            continue
        if weight > 0:
            prefer_with.append(tag)
        elif weight < 0:
            prefer_without.append(tag)
    return {
        Instance.AFFINITY_REQUIRE_WITH: [],
        Instance.AFFINITY_REQUIRE_WITHOUT: [],
        Instance.AFFINITY_PREFER_WITH: prefer_with,
        Instance.AFFINITY_PREFER_WITHOUT: prefer_without,
    }


def claim_only_denial(denials):
    """The one denial to publish when a claim refused the whole walk.

    ``place_on_candidates()`` returns a refusal per candidate, and a
    walk can mix stages: one node full, another refused by the cluster's
    unclaimed room. Those are capacity shortages and stay a 507. A walk
    in which *every* candidate was refused at the claim stage is a
    different fact -- the namespace has spent the capacity it declared,
    and no node in the cluster could have taken the instance -- and is
    answered 403. Returns that denial, or None if the walk was anything
    else.

    "Every candidate, or none" is not a coincidence: the claim guard is
    namespace-denominated and node-independent, so it gives the same
    answer at every candidate, and a mixed dict therefore means some
    candidate was refused for a reason a client should treat
    differently. Deciding on the mixture rather than on the presence of
    a claim denial is what keeps a cluster that is genuinely full from
    being reported as a namespace which is over its quota.

    One denial is returned rather than a merged summary because each
    denial's claim uuid and per-dimension figures are read either side
    of its own rollback, so only the pair from a single candidate is
    known to describe a single claim.

    This lives here rather than beside the endpoint which answers the
    403 because ``tenant_denial_extra()`` has to make the same choice:
    the figures the set level event publishes and the figures the
    response publishes are one fact, so they cannot be selected by two
    rules (issue 4568).
    """
    if not denials:
        return None
    walk = list(denials.values())
    if any(denial.get('failing_stage') != 'claim' for denial in walk):
        return None
    return walk[0]


def tenant_claim_dimensions(failing_stage, dimensions):
    """The part of a denial's dimensions a namespace may read.

    A denial's ``dimensions`` are named for the guard which refused, and
    only two of the three guards are denominated in anything a tenant
    may not see. A ``node`` denial reports that candidate's own
    ``limit``, ``used``, ``held``, ``cpu_load_1`` and
    ``expected_demand``; a ``cluster`` denial reports the cluster's
    totals net of what every other namespace has claimed. Both are the
    per-node and cluster-wide detail ``external_api/placement.py`` gates
    on ``caller_has_admin_rights()``, so neither may be evented against
    an instance (issue 5111).

    A ``claim`` denial is not like either. Its figures are built from
    ``_active_claim_for_namespace()`` -- the namespace's own
    ``limit_*``/``used_*`` with the request and the shortfall -- which is
    the namespace's own data, and ``claim_capacity_error()`` already
    returns exactly those figures to the caller in the 403 body. So
    withholding them from the instance's own record would leave the
    record and the refusal disagreeing about one fact (issue 4568) while
    hiding nothing: it would cost a tenant the only figures it can act
    on. They travel under ``claim_dimensions``, which is the key
    ``_event_claim_over_limit()`` already uses for namespace-denominated
    figures on a tenant-readable event.

    Returns an empty list for any other stage, so a caller gets the
    key-always-present shape the rest of this path uses without having
    to know which stages qualify.
    """
    if failing_stage != 'claim':
        return []
    return dimensions or []


def tenant_denial_extra(denials):
    """Render a capacity denials dict down to what its namespace may read.

    A denial carries the guard's working, and for the ``node`` and
    ``cluster`` stages that working is per-node and cluster-wide
    capacity detail -- see ``tenant_claim_dimensions()``, which draws
    the line this uses. The owning namespace reads an instance's event
    log through ``GET /instance/<ref>/events``, which is gated on
    ownership alone, so eventing those figures against the instance
    publishes them to a tenant (issue 5111).

    What a tenant is owed is the set level verdict, which is what this
    returns: how many candidates refused, which stages refused them,
    the claim which refused where one did, and -- where the whole walk
    was refused by that claim -- the claim's own figures. The claim
    half is included because a namespace's own ceiling is its own data,
    and because ``claim_capacity_error()`` publishes the same claim and
    the same dimensions in the 403 body, so the record the instance
    carries and the refusal the client reads stay the same fact (issue
    4568). The selection is ``claim_only_denial()``'s, which is the
    selection the 403 itself makes, for the same reason.

    Every key is always present, including when its value is empty, so
    a reader has one convention to handle rather than two: an empty
    ``claims`` means no claim refused, and an empty ``claim_dimensions``
    means no claim refused the whole walk. That is the convention the
    per-candidate denial event uses for its own ``claim``.

    The per-candidate node and cluster figures are not merely dropped:
    the refusal event ``place_on_candidates()`` writes against each
    refusing node keeps them, and node events are admin-only.
    """
    # Every claim-stage denial in one walk is the instance's namespace's
    # own claim, so this is a list only so that it cannot assert a
    # uniqueness nothing here checks.
    #
    # Every read in this function and in claim_only_denial() is a
    # .get(), including the ones inside a test that has already proved
    # the key truthy: a summary which raises KeyError mid-refusal turns
    # a 507 into a 500, which is the same failure mode the None stage
    # test exists for, and one convention is cheaper to keep right than
    # a per-key judgement about which denials can be trusted.
    claims = sorted({
        d.get('claim') for d in denials.values() if d.get('claim')})

    # Only a walk refused by the claim at every candidate, because that
    # is the only walk whose client is told the figures too. A mixture
    # is answered 507 with no figures at all, and an event carrying
    # them there would publish a claim figure the response withheld.
    whole_walk = claim_only_denial(denials)

    return {
        'candidates_refused': len(denials),
        'failing_stages': sorted({
            d.get('failing_stage') for d in denials.values()
            if d.get('failing_stage')}),
        'claims': claims,
        'claim_dimensions': (
            tenant_claim_dimensions(
                whole_walk.get('failing_stage'),
                whole_walk.get('dimensions'))
            if whole_walk is not None else []),
    }


# The failing stage a placement admission reports when the shape it was
# told to consume was no longer there to consume. It is not one of the
# capacity stages: nothing was short of room, the booking had simply
# gone, and the next thing to try is the same node with no booking at
# all. mariadb owns the value; this is the walker-side spelling of it,
# and it is named here because the walk below acts on it rather than
# recording it.
HOLD_DENIAL_STAGE = 'hold'


def requested_capacity(cpus, memory_mb, disk_spec):
    """The capacity triple a create of this shape charges.

    The one arithmetic for it, so a caller which has a request but not
    yet an instance -- the create handler, deciding whether a booking is
    big enough for what was asked -- asks the same question of the same
    numbers that ``Instance._capacity_claim`` asks of the instance it
    builds. Two spellings of this would be two answers to "does this
    fit", one of them deciding a refusal and the other deciding a
    drawdown.
    """
    return (cpus, memory_mb, mariadb.disk_spec_virtual_gb(disk_spec))


def best_fit_holds(namespace, shape, candidates):
    """The booking each candidate node would give this request, if any.

    A mapping of node uuid to hold *row* covering only the candidates
    which carry a booking this request fits inside. A namespace with no
    active claim, no booking on any of these candidates, or nothing
    booked large enough maps nothing, which is the answer for almost
    every create.

    The whole row and not just its uuid, because two callers need
    different parts of it and a second read for the second caller would
    be a second answer: the walk below consumes the booking by uuid,
    while the scheduler's capacity pre-filter needs the booked memory
    to tell this holder's own reservation from everybody else's on the
    same node (Scheduler._has_sufficient_ram).

    ``shape`` is the (cpus, memory_mb, disk_gb) triple the admission
    will charge -- Instance._capacity_claim -- rather than three figures
    recomputed here, so a booking cannot be matched against a different
    size from the one drawn down against it.

    The read is ordered best fit first, so the first row returned for a
    node is that node's best fit and nothing has to sort again: smallest
    by memory, then vCPUs, then disk, then the oldest booking, which
    leaves the larger bookings for the larger creates they were taken
    for.

    An empty candidate list is answered without asking the database. A
    failed read is deliberately not caught: turning a held create into
    an unheld one would quietly discard the guarantee a holder paid for,
    and the create path answers an unreachable database as a retryable
    condition rather than as a full cluster.
    """
    if not candidates:
        return {}

    cpus, memory_mb, disk_gb = shape
    best = {}
    for hold in mariadb.get_consumable_claim_holds(
            namespace, list(candidates), cpus, memory_mb, disk_gb):
        best.setdefault(hold['node_uuid'], hold)
    return best


def hold_ordered_candidates(candidates, holds):
    """``candidates`` with the booking-bearing ones brought to the front.

    Each candidate appears exactly once, and the two groups keep the
    scheduler's own ranking inside themselves. A candidate carrying a
    booking is tried before one which does not because the ranker
    deliberately spreads allocation away from the most committed nodes
    (shakenfist#3937), and a booking the ranker's own preference routes
    the create past defends nothing -- a hold promises a shape *on a
    node*.

    With nothing booked the list is returned in its original order,
    which is the case every create in a namespace that holds no
    bookings takes: this must not reorder a walk to serve a feature the
    namespace is not using.
    """
    if not holds:
        return list(candidates)

    return ([candidate for candidate in candidates if candidate in holds]
            + [candidate for candidate in candidates
               if candidate not in holds])


class Instance(dbowo):
    object_type = ObjectType.INSTANCE
    initial_version = 19
    current_version = 19

    # STORAGE_PATH-relative subdirectories this object type depends on to be
    # healthy on a node that hosts it. An instance needs its own COW disk
    # dir, the image cache it boots from, and the blob store its backing
    # image lives in.
    health_dependencies = ['instances', 'image_cache', 'blobs']

    # Attributes stored in MariaDB (everything else stays in etcd).
    # ``interfaces`` is deliberately absent: its column on
    # ``instance_attributes`` is dropped and the property queries
    # ``network_interfaces`` directly.
    # ``error`` maps to the ``error_message`` column, which is no longer
    # read or written by the error property -- the message now lives on
    # the object's state row like every other object type (issue 3899).
    # The column and this mapping remain for one release cycle as a
    # rollback fallback.
    MARIADB_ATTRIBUTES = {
        'placement', 'power_state', 'ports', 'enforced_deletes',
        'block_devices', 'agent_state',
        'agent_attributes', 'agent_operations', 'kvm_pid', 'error',
        'vsock_cids',
    }

    # docs/developer_guide/state_machine.md has a description of these states.
    STATE_INITIAL_ERROR = 'initial-error'
    STATE_PREFLIGHT = 'preflight'
    STATE_PREFLIGHT_ERROR = 'preflight-error'
    STATE_CREATING_ERROR = 'creating-error'
    STATE_CREATED_ERROR = 'created-error'
    STATE_DELETE_WAIT_ERROR = 'delete-wait-error'

    ACTIVE_STATES = {
        dbo.STATE_INITIAL, STATE_INITIAL_ERROR, STATE_PREFLIGHT,
        STATE_PREFLIGHT_ERROR, dbo.STATE_CREATING, STATE_CREATING_ERROR,
        dbo.STATE_CREATED, dbo.STATE_DELETE_WAIT, STATE_CREATED_ERROR,
        dbo.STATE_ERROR
    }
    HEALTHY_STATES = {
        dbo.STATE_INITIAL, STATE_PREFLIGHT, dbo.STATE_CREATING,
        dbo.STATE_CREATED
    }
    TERMINAL_STATES = {
        dbo.STATE_DELETED, dbo.STATE_DELETE_WAIT, dbo.STATE_HARD_DELETED,
        dbo.STATE_ERROR, STATE_INITIAL_ERROR, STATE_PREFLIGHT_ERROR,
        STATE_CREATING_ERROR, STATE_CREATED_ERROR, STATE_DELETE_WAIT_ERROR
    }
    ERROR_STATES = {
        dbo.STATE_ERROR, STATE_INITIAL_ERROR, STATE_PREFLIGHT_ERROR,
        STATE_CREATING_ERROR, STATE_CREATED_ERROR, STATE_DELETE_WAIT_ERROR
    }
    # Every state in which an instance is still a live row holding
    # something -- a placement, interfaces, disks -- which some caller
    # must eventually take away from it. That is ACTIVE_STATES plus
    # delete-wait-error, which ACTIVE_STATES omits even though such an
    # instance is precisely the one whose teardown did not complete; the
    # same gap gave shakenfist/daemons/network/maintain.py its
    # VXLAN_PROTECTING_INSTANCE_STATES. Resolved by the 'undeleted'
    # prefilter below, and used by the deleted-node sweep in sf-cluster,
    # where any state left out is an instance which can never be
    # deleted (issue 4868). A test asserts this is every state except
    # deleted and hard-deleted, so a new state joins it by default.
    UNDELETED_STATES = ACTIVE_STATES | {STATE_DELETE_WAIT_ERROR}

    state_targets = {
        None: (dbo.STATE_INITIAL, dbo.STATE_ERROR),
        dbo.STATE_INITIAL: (STATE_PREFLIGHT, dbo.STATE_DELETE_WAIT,
                            dbo.STATE_DELETED, STATE_INITIAL_ERROR),
        STATE_PREFLIGHT: (dbo.STATE_CREATING, dbo.STATE_DELETE_WAIT,
                          dbo.STATE_DELETED, STATE_PREFLIGHT_ERROR),
        dbo.STATE_CREATING: (dbo.STATE_CREATED, dbo.STATE_DELETE_WAIT,
                             dbo.STATE_DELETED, STATE_CREATING_ERROR,
                             dbo.STATE_ERROR),
        dbo.STATE_CREATED: (dbo.STATE_DELETE_WAIT, dbo.STATE_DELETED,
                            STATE_CREATED_ERROR, dbo.STATE_ERROR),
        STATE_INITIAL_ERROR: (dbo.STATE_DELETE_WAIT, dbo.STATE_DELETED,
                              dbo.STATE_ERROR),
        STATE_PREFLIGHT_ERROR: (dbo.STATE_DELETE_WAIT, dbo.STATE_DELETED,
                                dbo.STATE_ERROR),
        STATE_CREATING_ERROR: (dbo.STATE_DELETE_WAIT, dbo.STATE_DELETED,
                               dbo.STATE_ERROR),
        STATE_CREATED_ERROR: (dbo.STATE_DELETE_WAIT, dbo.STATE_DELETED,
                              dbo.STATE_ERROR),
        dbo.STATE_ERROR: (dbo.STATE_DELETE_WAIT, dbo.STATE_DELETED,
                          dbo.STATE_ERROR),
        dbo.STATE_DELETE_WAIT: (dbo.STATE_DELETED, STATE_DELETE_WAIT_ERROR),
        STATE_DELETE_WAIT_ERROR: (dbo.STATE_ERROR,),
        dbo.STATE_DELETED: None,
    }

    # The key on the placement attribute holding the scheduling stage
    # which refused this instance's last placement attempt. It lives on
    # that attribute because that is the record of placement attempts --
    # it already carries placement_attempts -- and because the attribute
    # is never cleared, so the annotation outlives the delete a
    # refusal enqueues and is still there when a client reads the
    # errored instance.
    REFUSAL_STAGE_KEY = 'refusal_stage'

    # The key on the placement attribute naming the capacity claim's
    # shape booking this placement consumed, written beside the node it
    # was consumed on because that is the pair which means anything: a
    # booking defends a shape on a node, so a reader asking which
    # booking an instance took is also asking where. Absent on a
    # placement which consumed nothing, which is almost all of them.
    CONSUMED_HOLD_KEY = 'hold'

    # Metadata - Reserved Keys
    METADATA_KEY_TAGS = 'tags'
    METADATA_KEY_AFFINITY = 'affinity'

    # The binary affinity model's four reserved names. They are keys
    # *inside* the value of METADATA_KEY_AFFINITY, not metadata keys of
    # their own: a second top level key would let a caller supply both
    # models at once and mean nothing coherent. The two value shapes are
    # told apart by type -- a dict of integers is the weighted form, a
    # dict of these names mapping to lists is the binary one.
    AFFINITY_REQUIRE_WITH = 'require_with_tag'
    AFFINITY_REQUIRE_WITHOUT = 'require_without_tag'
    AFFINITY_PREFER_WITH = 'prefer_with_tag'
    AFFINITY_PREFER_WITHOUT = 'prefer_without_tag'
    AFFINITY_BINARY_KEYS = (
        AFFINITY_REQUIRE_WITH, AFFINITY_REQUIRE_WITHOUT,
        AFFINITY_PREFER_WITH, AFFINITY_PREFER_WITHOUT)

    # Per-call memo of the instance_attributes row, only populated inside
    # an attribute_memo() block. Class level defaults so that an attribute
    # read during object construction doesn't need __init__ to have run.
    __attribute_memo = None
    __attribute_memo_depth = 0

    def __init__(self, static_values):
        self.upgrade(static_values)

        super().__init__(static_values.get('uuid'), static_values.get('version'))

        self.__cpus = static_values.get('cpus')
        self.__disk_spec = static_values.get('disk_spec')
        self.__memory = static_values.get('memory')
        self.__name = static_values.get('name')
        self.__namespace = static_values.get('namespace')
        self.__requested_placement = static_values.get('requested_placement')
        self.__ssh_key = static_values.get('ssh_key')
        self.__user_data = static_values.get('user_data')
        self.__video = static_values.get('video')
        self.__uefi = static_values.get('uefi', False)
        self.__configdrive = static_values.get(
            'configdrive', 'openstack-disk')
        self.__nvram_template = static_values.get('nvram_template')
        self.__secure_boot = static_values.get('secure_boot', False)
        self.__machine_type = static_values.get('machine_type', 'pc')
        self.__side_channels = static_values.get('side_channels', [])

        # The error from the most recent failed power on attempt. It is only
        # needed to explain a failed power_on() to its caller, so it lives
        # on this object rather than in the database.
        self._power_on_last_error = None

        if not self.__disk_spec:
            # This should not occur since the API will filter for zero disks.
            raise exceptions.InstanceBadDiskSpecification()

    @classmethod
    def _db_create(cls, object_uuid, metadata):
        """Create an Instance record in both etcd and MariaDB."""
        # Write to etcd (base class behavior)
        super()._db_create(object_uuid, metadata)

        # Also write static values to MariaDB
        _uuid = object_uuid if isinstance(object_uuid, UUID) else UUID(object_uuid)

        # Normalize values for Pydantic validation. The requested
        # placement is the node uuid string the API resolved from the
        # caller's placed_on; a dict-only check here used to discard it,
        # which defeated preflight's honour-or-error guard (issue 3496).
        requested_placement = metadata.get('requested_placement')
        if not isinstance(requested_placement, str) or not requested_placement:
            requested_placement = None

        video = metadata.get('video', {})
        if not isinstance(video, dict):
            video = {'model': str(video)} if video else {}

        side_channels = metadata.get('side_channels')
        if not isinstance(side_channels, list):
            side_channels = []

        data = InstanceData(
            uuid=_uuid,
            cpus=metadata.get('cpus', 0),
            disk_spec=metadata.get('disk_spec', []),
            memory=metadata.get('memory', 0),
            name=metadata.get('name', ''),
            namespace=metadata.get('namespace', ''),
            requested_placement=requested_placement,
            ssh_key=metadata.get('ssh_key'),
            user_data=metadata.get('user_data'),
            video=video,
            uefi=metadata.get('uefi', False),
            configdrive=metadata.get('configdrive', 'openstack-disk'),
            nvram_template=metadata.get('nvram_template'),
            secure_boot=metadata.get('secure_boot', False),
            machine_type=metadata.get('machine_type', 'pc'),
            side_channels=side_channels,
            version=metadata.get('version', cls.current_version)
        )
        if not mariadb.create_instance(data):
            raise RuntimeError(f'Failed to create instance {object_uuid} in MariaDB')

        # Create initial attributes record
        attrs = InstanceAttributesData(uuid=_uuid)
        if not mariadb.create_instance_attributes(attrs):
            raise RuntimeError(f'Failed to create instance attributes {object_uuid} in MariaDB')

    @staticmethod
    def _static_values_to_dict(data):
        """Convert InstanceData to the dict format used internally."""
        # The three container fields are copied rather than referenced,
        # for the reason set out under "A frozen model is not a deep
        # frozen model" in docs/developer_guide/coding_rules.md: data is
        # the model mariadb.get_instance() parks in the process wide
        # object cache, and frozen=True on it stops attribute assignment
        # rather than mutation of a list or dict field's contents.
        # Nothing mutates these today, but sidechannel's
        # instance_sidechannel_cache holds side_channels for the
        # daemon's lifetime, which is the shared ownership that made the
        # agentoperation case bite.
        return {
            'uuid': str(data.uuid),
            'cpus': data.cpus,
            'disk_spec': list(data.disk_spec),
            'memory': data.memory,
            'name': data.name,
            'namespace': data.namespace,
            'requested_placement': data.requested_placement,
            'ssh_key': data.ssh_key,
            'user_data': data.user_data,
            'video': dict(data.video),
            'uefi': data.uefi,
            'configdrive': data.configdrive,
            'nvram_template': data.nvram_template,
            'secure_boot': data.secure_boot,
            'machine_type': data.machine_type,
            'side_channels': list(data.side_channels),
            'version': data.version,
        }

    @classmethod
    def _db_get(cls, object_uuid):
        """Get Instance static values from MariaDB."""
        _uuid = object_uuid if isinstance(object_uuid, UUID) else UUID(object_uuid)
        data = mariadb.get_instance(_uuid)
        if not data:
            return None

        result = cls._static_values_to_dict(data)
        if result.get('version', 0) != cls.current_version:
            if not cls.upgrade_supported:
                raise exceptions.BadObjectVersion(
                    f'Unsupported object version - {cls.object_type}: {result}')
        return result

    @classmethod
    def filter(cls, filters):
        """Override base class to use MariaDB instead of etcd.

        Documented fallback: ``Instance.from_db_by_ref`` is the
        live name-lookup path and pushes its predicates to SQL
        via ``find_instances``. ``filter()`` exists so the
        predicate API on ``DatabaseBackedObject.from_db_by_ref``
        keeps a usable implementation, even though no in-tree
        caller currently reaches it.
        """
        for data in mariadb.get_all_instances():  # nopushdown: fallback (see docstring)
            obj = cls(cls._static_values_to_dict(data))
            if all(f(obj) for f in filters):
                yield obj

    @classmethod
    def from_db_by_ref(cls, object_ref, namespace=None):
        """Look up an instance by UUID or by name within a namespace.

        UUID lookups short-circuit to from_db. Name lookups push
        state + namespace + name down to a single indexed SQL
        query via mariadb.find_instances.

        The body, including the namespace collapse and the guard
        against a null ref, lives in
        baseobject._from_db_by_ref_pushdown.
        """
        return cls._from_db_by_ref_pushdown(
            object_ref, namespace, mariadb.find_instances,
            lambda data: cls(cls._static_values_to_dict(data)))

    @contextmanager
    def attribute_memo(self):
        """Serve MariaDB attribute reads in this block from one row fetch.

        Every MariaDB-backed attribute lives in the same
        ``instance_attributes`` row, but ``_db_get_attribute`` fetches
        that row per read, so a caller reading several attributes (an
        external view reads nine) issues that many identical
        ``GetInstanceAttributes`` RPCs. Inside this block the row is
        fetched at most once and reused.

        This is a per-call memo, not a cache: it is discarded when the
        block exits and invalidated by any attribute write inside it, so
        nothing outside the block observes different staleness. Reads
        inside the block share one row object, so a caller must not
        mutate a returned value in place and then re-read it.
        """
        self.__attribute_memo_depth += 1
        try:
            yield
        finally:
            self.__attribute_memo_depth = max(
                0, self.__attribute_memo_depth - 1)
            if not self.__attribute_memo_depth:
                self.__attribute_memo = None

    def _db_get_attribute(self, attribute, default=None):
        """Get an attribute, routing MariaDB-stored attributes appropriately."""
        if attribute in self.MARIADB_ATTRIBUTES:
            _uuid = self.uuid if isinstance(self.uuid, UUID) else UUID(self.uuid)
            attrs = self.__attribute_memo
            if not attrs:
                attrs = mariadb.get_instance_attributes(_uuid)
                if not attrs:
                    attrs = InstanceAttributesData(uuid=_uuid)
                    mariadb.create_instance_attributes(attrs)
                if self.__attribute_memo_depth:
                    self.__attribute_memo = attrs

            # Map the attribute name to the model field
            field_name = attribute
            if attribute == 'error':
                field_name = 'error_message'

            val = getattr(attrs, field_name, None)

            # Handle special cases for compatibility with etcd format
            if attribute == 'kvm_pid':
                if val is not None:
                    return {'pid': val}
                return default if default is not None else {}
            if attribute == 'error':
                if val:
                    return {'message': val}
                return default if default is not None else {}
            if attribute == 'interfaces':
                return val if val else (default if default is not None else [])

            if val is not None:
                return val
            return default if default is not None else {}

        # Fall through to etcd for non-MariaDB attributes
        # (metadata, last_cluster_operation, vsock_cid:*, etc.)
        return super()._db_get_attribute(attribute, default)

    def _db_set_attribute(self, attribute, value):
        """Set an attribute, routing MariaDB-stored attributes appropriately."""
        if attribute in self.MARIADB_ATTRIBUTES:
            # Writing an attribute invalidates any memo of the row, both so
            # this read-modify-write starts from fresh data and so later
            # reads in an enclosing attribute_memo() block see the new value.
            self.__attribute_memo = None

            _uuid = self.uuid if isinstance(self.uuid, UUID) else UUID(self.uuid)
            attrs = mariadb.get_instance_attributes(_uuid)
            if not attrs:
                attrs = InstanceAttributesData(uuid=_uuid)
                mariadb.create_instance_attributes(attrs)

            # Map the attribute name to the model field
            if attribute == 'kvm_pid':
                field = 'kvm_pid'
                attrs.kvm_pid = value.get('pid') if isinstance(value, dict) else value
            elif attribute == 'error':
                field = 'error_message'
                attrs.error_message = value.get('message', '') if isinstance(value, dict) else str(value)
            elif attribute == 'agent_state':
                field = 'agent_state'
                if hasattr(value, 'model_dump'):
                    attrs.agent_state = value.model_dump()
                else:
                    attrs.agent_state = value
            else:
                field = attribute
                setattr(attrs, attribute, value)

            # Only write the column we are setting. Writing the whole
            # row here is a cross-attribute lost update: this method is
            # get-row, set-one-field, write-row, and two writers of
            # different attributes on different nodes (the sidechannel
            # monitor's agent state cache and the API's agent operation
            # enqueue) can interleave so the second write reverts the
            # first writer's committed column to the stale value it
            # read. Observed as an enqueued agent operation vanishing
            # from the queue while its state stayed 'queued'.
            mariadb.update_instance_attributes(attrs, fields=[field])
            self._log_attribute_mutation(attribute, value)
            return

        # Fall through to etcd for non-MariaDB attributes
        super()._db_set_attribute(attribute, value)

    @classmethod
    def new(cls, name=None, cpus=None, memory=None, namespace=None, ssh_key=None,
            disk_spec=None, user_data=None, video=None, requested_placement=None,
            instance_uuid=None, uefi=False, configdrive=None, nvram_template=None,
            secure_boot=False, machine_type='pc', side_channels=None):
        if not configdrive:
            configdrive = 'openstack-disk'

        # NOTE(mikal): we don't support creating older versions of objects here.
        # I am not sure if that makes sense (what do you do if you need to make
        # an older version but the caller requested a feature which requires the
        # newer version?), but will call it out for now as a gap.
        static_values = {
            'cpus': cpus,
            'disk_spec': disk_spec,
            'memory': memory,
            'name': name,
            'namespace': namespace,
            'requested_placement': requested_placement,
            'ssh_key': ssh_key,
            'user_data': user_data,
            'video': video,
            'uefi': uefi,
            'configdrive': configdrive,
            'nvram_template': nvram_template,
            'secure_boot': secure_boot,
            'machine_type': machine_type,
            'side_channels': side_channels,

            'version': cls.current_version
        }

        Instance._db_create(instance_uuid, static_values)
        static_values['uuid'] = instance_uuid
        i = Instance(static_values)
        i.state = cls.STATE_INITIAL
        i._db_set_attribute('power_state', {'power_state': cls.STATE_INITIAL})
        return i

    def external_view(self):
        # Building the view reads nine MariaDB-backed attributes, all of
        # which live in a single instance_attributes row. Memo the row for
        # the duration of the call so we make one database round trip
        # instead of nine.
        with self.attribute_memo():
            return self._build_external_view()

    def _build_external_view(self):
        # If this is an external view, then mix back in attributes that users
        # expect
        i = self._external_view()
        error_message = self.error
        error_stage = self.refusal_stage if error_message else None
        i.update({
            'cpus': self.cpus,
            'disk_spec': self.disk_spec,
            'memory': self.memory,
            'name': self.name,
            'namespace': self.namespace,
            'ssh_key': self.ssh_key,
            'user_data': self.user_data,
            'video': self.video,
            'uefi': self.uefi,
            'configdrive': self.configdrive,
            'nvram_template': self.nvram_template,
            'secure_boot': self.secure_boot,
            'machine_type': self.machine_type,
            'side_channels': self.side_channels,
            'agent_state': self.agent_state.value,
            'agent_start_time': self.agent_start_time,
            'agent_system_boot_time': self.agent_system_boot_time,
            'error_message': error_message,
            # The refusal which errored the instance, machine readable:
            # the scheduling stage which refused it and whether waiting
            # can clear that refusal. Both are None/False for an error
            # which was not a scheduling refusal, and the transient flag
            # is the server's answer rather than the client's, so a
            # client never has to classify a stage itself (issue 4568).
            'error_stage': error_stage,
            'error_transient': constants.capacity_refusal_is_transient(
                error_stage or ''),
            'last_cluster_operation': self.last_cluster_operation,
            'has_pending_operations': self.has_pending_cluster_operation(
                raise_on_error=True)
        })

        if self.requested_placement:
            i['requested_placement'] = self.requested_placement

        external_attribute_key_whitelist = [
            'console_port',
            'node',
            'power_state',
            'vdi_port',
            'vdi_tls_port'
        ]

        # Ensure that missing attributes still get reported
        for attr in external_attribute_key_whitelist:
            i[attr] = None

        for attrname in ['placement', 'power_state', 'ports']:
            d = self._db_get_attribute(attrname)
            for key in d:
                if key not in external_attribute_key_whitelist:
                    continue

                # We skip keys with no value
                if d[key] is None:
                    continue

                i[key] = d[key]

        # Mix in details of the instance's interfaces to reduce API round trips
        # for clients.
        i['interfaces'] = [ni.external_view() for ni in self.interfaces]

        # Mix in details of the configured disks. We don't have all the details
        # in the block devices structure until _initialize_block_devices() is
        # called. If not yet configured, we just return None.
        i['disks'] = []
        for disk in self.block_devices.get('devices', []):
            i['disks'].append({
                'device': disk['device'],
                'bus': disk['bus'],
                'size': disk.get('size'),
                'blob_uuid': disk.get('blob_uuid'),
                'snapshot_ignores': disk.get('snapshot_ignores')
            })

        # Mix in the agent operations which have not finished yet. If you want
        # to see _all_ agent operations, then use the agentoperation REST API
        # instead. The dispatch queue is not quite that list: a finished head
        # stays on it until agent_operation_next() next runs and retires it,
        # which can be a while after the operation completed, so finished
        # operations are skipped here rather than reported as outstanding.
        i['agent_operations_queue'] = []
        for agentop_uuid in self.agent_operations_queued():
            aop = AgentOperation.from_db(agentop_uuid)
            if not aop:
                continue
            if aop.state.value in AgentOperation.TERMINAL_STATES:
                continue
            i['agent_operations_queue'].append(aop.external_view())

        # Add object references (what references this instance and what this
        # instance references)
        refs_to = mariadb.get_references_to(ObjectType.INSTANCE, self.uuid)
        refs_from = mariadb.get_references_from(ObjectType.INSTANCE, self.uuid)
        i['references_to'] = references_to_grouped_dict(refs_to)
        i['references_from'] = references_to_grouped_dict(refs_from)

        return i

    # Static values
    @property
    def cpus(self):
        return self.__cpus

    @property
    def disk_spec(self):
        return self.__disk_spec

    @property
    def memory(self):
        return self.__memory

    @property
    def name(self):
        return self.__name

    @property
    def namespace(self):
        return self.__namespace

    @property
    def requested_placement(self):
        return self.__requested_placement

    @property
    def ssh_key(self):
        return self.__ssh_key

    @property
    def user_data(self):
        return self.__user_data

    @property
    def video(self):
        return self.__video

    @property
    def uefi(self):
        return self.__uefi

    @property
    def configdrive(self):
        return self.__configdrive

    @property
    def nvram_template(self):
        return self.__nvram_template

    @property
    def secure_boot(self):
        return self.__secure_boot

    @property
    def machine_type(self):
        return self.__machine_type

    @property
    def side_channels(self):
        return self.__side_channels

    @property
    def instance_path(self):
        return os.path.join(config.STORAGE_PATH, 'instances', str(self.uuid))

    # Calculated properties
    @property
    def domain_xml_path(self):
        return os.path.join(self.instance_path, 'original_domain.xml')

    # Values routed to attributes, writes are via helper methods.
    @property
    def affinity(self):
        return self.metadata.get(self.METADATA_KEY_AFFINITY, {})

    @property
    def placement(self):
        return self._db_get_attribute('placement')

    @property
    def refusal_stage(self):
        return self.placement.get(self.REFUSAL_STAGE_KEY)

    def _record_refusal_stage(self, stage):
        """Record which scheduling stage refused this instance, if any.

        Called with the stage every time an error is recorded, and with
        None when the error has nothing to do with scheduling, so the
        stage always describes the error beside it rather than an older
        refusal. Writes nothing when the value has not moved.
        """
        # Checked before the lock is taken as well as after it, because
        # every error path calls this and almost none of them move the
        # value: an unlocked read is enough to decide there is nothing
        # to write, and the locked read is what makes the write safe.
        if self.refusal_stage == stage:
            return

        with self.get_lock_attr('placement', 'Instance placement refusal'):
            placement = copy.deepcopy(self.placement)
            if placement.get(self.REFUSAL_STAGE_KEY) == stage:
                return
            if stage:
                placement[self.REFUSAL_STAGE_KEY] = stage
            else:
                placement.pop(self.REFUSAL_STAGE_KEY, None)
            self._db_set_attribute('placement', placement)

    @property
    def power_state(self):
        return self._db_get_attribute('power_state')

    @property
    def ports(self):
        return self._db_get_attribute('ports')

    @ports.setter
    def ports(self, ports):
        self._db_set_attribute('ports', ports)

    @property
    def enforced_deletes(self):
        return self._db_get_attribute('enforced_deletes')

    @property
    def block_devices(self):
        return self._db_get_attribute('block_devices')

    @property
    def interfaces(self):
        """Currently-attached NetworkInterface objects, in ``order``.

        Queried live from the network_interfaces table
        (instance_uuid is an indexed column), rather than kept
        as a cached list of UUID strings on instance_attributes,
        which was a hand-maintained copy of what the table already
        holds.

        The list is ordered by the per-instance interface index,
        ascending. That ordering is part of what this property
        promises, not an accident of row order:
        ``_direct_find_network_interfaces()`` applies the ``ORDER
        BY`` and the gRPC path serves its rows from that same
        function, so both database paths agree. Callers which care
        -- the default-route choice in the config drive, the delete
        and restore sweeps -- therefore do not sort again.
        """
        criteria = ObjectFilterCriteria(
            states=list(interface.NetworkInterface.ACTIVE_STATES),
            instance_uuid=str(self.uuid),
        )
        return [
            interface.NetworkInterface(
                interface.NetworkInterface._static_values_to_dict(d))
            for d in mariadb.find_network_interfaces(criteria)
        ]

    @property
    def tags(self):
        return self.metadata.get(self.METADATA_KEY_TAGS, None)

    @property
    def agent_state(self):
        db_data = self._db_get_attribute('agent_state')
        if not db_data:
            return baseobject.State(value=None, update_time=0)
        return baseobject.State(**db_data)

    @agent_state.setter
    def agent_state(self, new_value):
        orig = self.agent_state
        if orig.value == new_value:
            return

        new_state = baseobject.State(value=new_value, update_time=time.time())
        self._db_set_attribute('agent_state', new_state)

    def record_observed_agent_state(self, new_value):
        """Record an agent state the sidechannel monitor observed.

        Nothing the agent said is still true of a guest whose vCPUs are
        frozen, so a reading which disagrees with the recorded power state
        is replaced by the value that power state demands. Returns True if
        new_value is what ended up recorded, and False if it was replaced,
        in which case the caller must not cache new_value: see
        docs/developer_guide/agent_protocol.md, which has the two rules
        this depends on and what happens without them (issue 4485).

        The power state is read again after the write, which is what makes
        this safe without a lock; the read before it only keeps an already
        paused instance from having a reading of ready written and then
        immediately replaced.
        """
        not_running = self._agent_state_when_not_running()
        if not not_running:
            self.agent_state = new_value
            not_running = self._agent_state_when_not_running()
            if not not_running:
                return True

        if not_running == new_value:
            return True

        self.agent_state = not_running
        return False

    def _agent_state_when_not_running(self):
        """The agent state the recorded power state demands, or None if the
        guest is recorded as running."""
        return AGENT_STATE_WHEN_NOT_RUNNING.get(
            self.power_state.get('power_state'))

    @property
    def agent_start_time(self):
        db_data = self._db_get_attribute('agent_attributes')
        return db_data.get('start_time')

    @agent_start_time.setter
    def agent_start_time(self, new_value):
        with self.get_lock_attr('agent_attributes', 'Update agent attributes'):
            db_data = self._db_get_attribute('agent_attributes')
            db_data['start_time'] = new_value
            self._db_set_attribute('agent_attributes', db_data)

    @property
    def agent_system_boot_time(self):
        db_data = self._db_get_attribute('agent_attributes')
        return db_data.get('system_boot_time')

    @agent_system_boot_time.setter
    def agent_system_boot_time(self, new_value):
        with self.get_lock_attr('agent_attributes', 'Update agent attributes'):
            db_data = self._db_get_attribute('agent_attributes')
            db_data['system_boot_time'] = new_value
            self._db_set_attribute('agent_attributes', db_data)

    @property
    def agent_facts(self):
        db_data = self._db_get_attribute('agent_attributes')
        return db_data.get('facts')

    @agent_facts.setter
    def agent_facts(self, new_value):
        with self.get_lock_attr('agent_attributes', 'Update agent facts'):
            db_data = self._db_get_attribute('agent_attributes')
            db_data['facts'] = new_value
            self._db_set_attribute('agent_attributes', db_data)

    @property
    def kvm_pid(self):
        return self._db_get_attribute('kvm_pid').get('pid')

    @kvm_pid.setter
    def kvm_pid(self, pid):
        if self.kvm_pid == pid:
            return
        self._db_set_attribute('kvm_pid', {'pid': pid})

    def vsock_cid(self, channel):
        cids = self._db_get_attribute('vsock_cids')
        if not cids:
            return None
        return cids.get(channel)

    def set_vsock_cid(self, channel, cid):
        with self.get_lock_attr('vsock_cids', 'Set vsock CID'):
            cids = self._db_get_attribute('vsock_cids') or {}
            cids[channel] = cid
            self._db_set_attribute('vsock_cids', cids)

    # Implementation
    def _initialize_block_devices(self):
        bus = _get_defaulted_disk_bus(self.disk_spec[0])
        root_device = _get_disk_device(bus, 0)
        config_device = _get_disk_device(bus, 1)

        disk_type = 'qcow2'

        blob_uuid = self.disk_spec[0].get('blob_uuid')
        block_devices = {
            'devices': [
                {
                    'type': disk_type,
                    'size': _safe_int_cast(self.disk_spec[0].get('size')),
                    'device': root_device,
                    'bus': bus,
                    'path': os.path.join(self.instance_path, root_device),
                    'base': self.disk_spec[0].get('base'),
                    'blob_uuid': blob_uuid,
                    'present_as': _get_defaulted_disk_type(self.disk_spec[0]),
                    'snapshot_ignores': False,
                    'cache_mode': constants.DISK_CACHE_MODE
                }
            ],
            'extracommands': []
        }

        i = 1
        if self.configdrive == 'openstack-disk':
            block_devices['devices'].append(
                {
                    'type': 'raw',
                    'device': config_device,
                    'bus': bus,
                    'path': os.path.join(self.instance_path, config_device),
                    'present_as': 'disk',
                    'snapshot_ignores': True,
                    'cache_mode': constants.DISK_CACHE_MODE,
                    'is_configdrive': True
                }
            )
            i += 1

        for d in self.disk_spec[1:]:
            bus = _get_defaulted_disk_bus(d)
            device = _get_disk_device(bus, i)
            disk_path = os.path.join(self.instance_path, device)
            blob_uuid = d.get('blob_uuid')

            block_devices['devices'].append({
                'type': disk_type,
                'size': _safe_int_cast(d.get('size')),
                'device': device,
                'bus': bus,
                'path': disk_path,
                'base': d.get('base'),
                'blob_uuid': blob_uuid,
                'present_as': _get_defaulted_disk_type(d),
                'snapshot_ignores': False,
                'cache_mode': constants.DISK_CACHE_MODE
            })

            i += 1

        # NVME disks require a different treatment because libvirt doesn't natively
        # support them yet. werror/rerror=stop are the qemu-commandline equivalent
        # of the error_policy/rerror_policy='stop' we set on libvirt-managed disks
        # in libvirt.tmpl: without them an NVME-bus disk would fall back to qemu's
        # default 'report' policy and pass a backing-store I/O error to the guest
        # while the domain kept running, which is exactly the failure the disk
        # error policy exists to make visible (the domain pauses instead).
        #
        # discard=unmap is the same story for guest TRIM: qemu defaults to
        # discard=ignore, so without it the NVME device accepts the guest's
        # dataset management deallocate and drops it, and the image only ever
        # grows (issue 5008). It is the qemu-commandline equivalent of the
        # discard='unmap' libvirt.tmpl sets on the buses it does render, and
        # like that attribute it is only set for a writable disk: a cdrom's
        # backing file is a hard link into the shared image cache.
        nvme_counter = 0
        for d in block_devices['devices']:
            if d['bus'] == 'nvme':
                nvme_counter += 1
                discard = ''
                if d.get('present_as') == 'disk':
                    discard = ',discard=unmap'
                block_devices['extracommands'].extend([
                    '-drive',
                    f'file={d["path"]},format={d["type"]},if=none,'
                    f'id=NVME{nvme_counter},werror=stop,rerror=stop{discard}',
                    '-device', f'nvme,drive=NVME{nvme_counter},serial=nvme-{nvme_counter}'
                ])

        nvram_template = self.nvram_template

        block_devices['finalized'] = False

        # Record blob references in the object_references table. Each disk
        # gets its own reference with the disk index as the value. A disk
        # named by image URL rather than by blob has no blob to reference
        # yet, so it is recorded again by _record_disk_blob_references()
        # once create() has resolved it.
        for disk_idx, disk in enumerate(self.disk_spec):
            disk_blob_uuid = disk.get('blob_uuid')
            if disk_blob_uuid:
                disk_blob = blob.Blob.from_db(disk_blob_uuid)
                if disk_blob:
                    disk_blob.add_disk_reference(self.uuid, disk_idx)

        # Record nvram_template reference if present
        if nvram_template:
            nvram_blob = blob.Blob.from_db(nvram_template)
            if nvram_blob:
                nvram_blob.add_nvram_template_reference(self.uuid)

        return block_devices

    def _record_disk_blob_references(self, block_devices):
        """Reference the blobs the finalized block devices actually name.

        A disk given as an image URL carries no blob uuid in disk_spec --
        create() resolves it from the artifact's most recent index, long
        after _populate_block_devices() recorded its references -- so for
        the common case of an instance booted from an image nothing ever
        referenced the backing blob. The blob then lived on the artifact
        index alone, and delete_old_versions() drops that the moment a
        newer version of the image lands, leaving a running instance's
        backing image with a reference count of zero and only the reapers'
        300 second last_used timer to protect it (issue 5326).

        Indexes are disk_spec indexes, matching the references written in
        _populate_block_devices(), so a disk which was already referenced
        there is refreshed rather than duplicated. A config drive is not a
        disk_spec entry and holds no index.
        """
        disk_idx = 0
        for device in block_devices.get('devices', []):
            if device.get('is_configdrive'):
                continue
            disk_blob_uuid = device.get('blob_uuid')
            if disk_blob_uuid:
                disk_blob = blob.Blob.from_db(disk_blob_uuid)
                if disk_blob:
                    disk_blob.add_disk_reference(self.uuid, disk_idx)
            disk_idx += 1

    def _record_domain_xml(self):
        with util_libvirt.LibvirtConnection() as lc:
            inst = lc.get_domain_from_sf_uuid(self.uuid)
            if inst:
                xml_desc = inst.XMLDesc(0)
                self.add_event(
                    EVENT_TYPE_MUTATE, 'libvirt domain XML',
                    extra={
                        'xml': xml_desc
                    })
            else:
                self.add_event(
                    EVENT_TYPE_STATUS, 'libvirt reports domain undefined')

    @property
    def _capacity_claim(self):
        """This instance's resource claim, as the capacity ledger counts it.

        The three dimensions come from static values, so they are stable
        for the life of the instance and readable right up until
        hard_delete() removes the row. Disk is the summed *virtual* size
        of the disk spec, computed by the reconciler's own reference
        implementation so acquire and release cannot drift from the
        counters the reconciler recomputes from ground truth.

        Through requested_capacity() rather than computed here, so the
        triple an instance charges and the triple a request is measured
        against before there is an instance are one arithmetic.
        """
        return requested_capacity(self.cpus, self.memory, self.disk_spec)

    def _admit_placement(self, location, old_location, placement, enforce,
                         enforce_demand, hold_uuid=''):
        """Draw down capacity for a placement and write it, atomically.

        One RPC performs the guarded counter updates, the placement
        attribute write and the placement reference rewrite in a single
        database transaction (D1). Returns the reply so the caller can
        emit events from it.

        When ``enforce`` is False the guard must not refuse -- these are
        the ground-truth writers recording where a libvirt domain
        already is -- but such a write must still be loud when it
        pushes a node past its limits, and the reply of a
        non-enforced admission cannot say whether it did: it carries the
        post-admit counters but not the limits they were compared
        against. So the guarded call is made first and used as the
        probe. If it admits, the placement is recorded and within
        limits, at the cost of no extra RPC. If it is denied, nothing
        was written (the denial rolls its transaction back), the denial
        detail names the dimensions which would have been exceeded, and
        the placement is then recorded unguarded. The over-limit event is
        emitted only once that unguarded write has actually succeeded --
        an event claiming a placement was recorded, followed by a failed
        recording, would be an audit trail which lies.

        The probe waives the D13 demand clause: demand is a spreader,
        never a capacity bound, so a demand-only refusal is not an
        over-limit condition and must not emit the event -- on the small
        or busy clusters where demand runs hot, it would fire on routine
        ground-truth writes and cost each one a second RPC. (When
        ``enforce`` is True this same call is the admission rather than
        a probe, and ``enforce_demand`` is honoured as passed.)

        ``hold_uuid`` is passed through to both calls, so a consuming
        placement consumes the same booking whichever of them records
        it. Only the scheduler-driven walk sets it, and that walk always
        enforces, so the second call never actually carries one; passing
        it anyway is what keeps the two calls the same statement.
        """
        cpus, memory_mb, disk_gb = self._capacity_claim
        # NOTE(mikal): the RPC writes the placement column itself, so the
        # caller has to hand it the same bytes the generic attribute
        # write path would have stored -- hence mariadb's own serializer
        # rather than util_json's (which indents and sorts).
        placement_json = mariadb.json_dumps(placement)

        result = mariadb.admit_instance_placement(
            str(self.uuid), self.namespace, location, cpus, memory_mb,
            disk_gb, placement_json, old_node_uuid=old_location,
            enforce=True,
            enforce_demand=(enforce_demand and enforce),
            hold_uuid=hold_uuid)

        if not enforce and result['success'] and not result['admitted']:
            denial = result
            result = mariadb.admit_instance_placement(
                str(self.uuid), self.namespace, location, cpus, memory_mb,
                disk_gb, placement_json, old_node_uuid=old_location,
                enforce=False, enforce_demand=enforce_demand,
                hold_uuid=hold_uuid)
            if result['success']:
                self._event_admission_over_limit(location, denial)

        # The claim over-limit accounting, deliberately read from
        # ``result`` *after* the rebinding above so it comes from
        # whichever reply actually recorded the placement -- which is the
        # same reasoning the over-limit event's placement documents.
        # On the probe-then-force path the probe's denial rolled its
        # transaction back, so it charged no claim and can carry no
        # exceedance; eventing from it would announce a claim drawdown
        # that was undone. And ``admitted`` gates both replies, because a
        # placement which was not recorded consumed nothing. Not
        # conditional on ``enforce`` either, even though an enforced
        # create which would take a namespace over its claim is now
        # refused rather than reaching here: the reply says whether a
        # claim went over, and asking it is both weaker and more durable
        # than enumerating which callers can still produce one.
        if result['admitted'] and result['claim_over_limit']:
            self._event_claim_over_limit(location, result)

        return result

    def _event_denial_figures(self, message, location, result, extra=None):
        """Record a capacity denial's own figures against the node that refused.

        The second half of every capacity denial event on this path, and
        the only half allowed to carry the guard's working *for the
        guards whose working is not the tenant's own data*: for a
        ``node`` denial the candidate's own ``limit``, ``used``,
        ``held``, ``cpu_load_1`` and ``expected_demand``, and for a
        ``cluster`` denial the cluster's totals net of what every
        namespace has claimed. An event addressed to the instance is
        published to the namespace which owns the instance, so those
        figures may only be addressed to the refusing node, whose
        ``NodeEventsEndpoint`` is ``caller_is_admin`` -- see
        ``tenant_denial_extra()`` and the coding rule it cites (issue
        5111). The tenant-facing half names the node and the stage.

        A ``claim`` denial's dimensions are the third case and are not
        node or cluster data at all, so they are on the tenant's half
        as well, as ``claim_dimensions`` -- see
        ``tenant_claim_dimensions()``. They stay on this half too,
        unfiltered and under ``dimensions`` like every other stage,
        rather than being moved: ``tools/ci_headroom_report.py`` reads
        ``dimensions`` out of this event for every stage and counts an
        event which does not carry the key as *malformed* rather than
        as a denial with nothing exceeded (``_dimensions_of()``), so a
        stage-dependent key here would report every claim refusal in a
        CI run as an event shape the tool does not recognise. One
        uniform admin record, and the tenant's half carries the subset
        which is the tenant's own.

        ``message`` is deliberately the same message the tenant-facing
        half carries, and this is the half which keeps the Loki echo
        (its caller suppresses the other). One denial is therefore still
        one line on the log stream, and it is the line with the figures
        on it: ``tools/ci_headroom_report.py`` censuses its three guard
        messages out of that stream by message alone and tallies each
        occurrence's ``dimensions``, so a second echo carrying none
        would double every count and report the denial as having no
        dimensions recorded. Same one-fact-two-events shape as the
        namespace copy in ``_event_claim_over_limit()``, with the
        suppression on the other half of the pair because here it is the
        node, not the instance, which may read the figures.
        """
        # The caller's extra first, so the three fields this function
        # exists to record cannot be silently replaced by a caller
        # which happens to use one of their names. No current caller
        # does; the contract is that this half is the one which carries
        # the guard's working, which is worth being structural.
        figures = {
            **(extra or {}),
            'instance': str(self.uuid),
            'failing_stage': result['failing_stage'],
            'dimensions': result['dimensions'],
        }
        eventlog.add_event(
            EVENT_TYPE_AUDIT, ObjectType.NODE, location, message,
            extra=figures)

    def _event_node_figures(self, message, node_uuid, extra, figures):
        """Publish one placement event to its namespace and to its node.

        The non-denial sibling of ``_event_denial_figures()``, and the
        same rule for the same reason: an event addressed to an instance
        is published to the namespace which owns it, so a figure
        denominated in a *node* -- that node's committed counters after
        the write, its demand estimate, the per-dimension drift a clamp
        recorded -- may only be addressed to the node itself, whose
        ``NodeEventsEndpoint`` is ``caller_is_admin``. ``POST
        /placement`` gates the same class of figure on
        ``caller_has_admin_rights()``, and where two surfaces carry the
        same figures the stricter one is the project's position (issue
        5128).

        ``extra`` is the namespace's half and ``figures`` the node's.
        They are two dicts built by the caller rather than one dict
        split here, because a field then has to be put on one side or
        the other to be published at all: a filter over one dict would
        publish a key it did not recognise to the tenant, which is
        failing open on precisely the decision this function exists to
        make.

        The node's copy keeps the Loki echo and names the instance in
        ``extra.instance``, exactly as the denial half does, so one fact
        is still one line on the log stream and it is the line with the
        figures on it. It also carries the tenant's half, as
        ``scheduler._publish_decision()``'s admin copy does: a node's
        event log is read by an administrator diagnosing a placement,
        and a record saying only "these counters moved" without saying
        what was placed or released is one they have to cross-reference
        the instance to use. Nothing is disclosed by doing so -- the
        object is admin-only either way.

        A caller with figures but no node to address them to publishes
        the namespace's half alone and drops the figures: fail closed on
        a field, because publishing them to the tenant instead is the
        leak this function closes. Callers therefore pass whichever node
        they can name -- the ``hard_delete()`` release sweep knows the
        instance rather than its node, so it passes the node the release
        reply named counters for -- and what is left over is only the
        case where no node can be named at all.

        ``node_uuid`` is the node whose event log an administrator will
        look in, which for the counter figures is the node they are
        denominated in and for a clamp is the node the placement
        touched. A clamp is the one set here which is not necessarily
        the named node's: ``clamps`` can name a namespace claim, the
        cluster unclaimed sums, or the *old* node of a move, so the
        record is read from ``clamps[].counter`` rather than from the
        object it is addressed to. Addressing it to the drifted counter
        instead is not open to it -- one clamp event can carry several
        counters, and two of the three kinds are not nodes.
        """
        if figures and node_uuid:
            # Caller dicts first and the structural field last, as
            # ``_event_denial_figures()`` spells it and for the reason
            # it documents: ``instance`` is the one field the Loki
            # census and the cluster-CI reader match these records on,
            # so a caller which happens to use the name must not be
            # able to relabel which instance the record is about.
            eventlog.add_event(
                EVENT_TYPE_AUDIT, ObjectType.NODE, node_uuid, message,
                extra={**(extra or {}), **figures,
                       'instance': str(self.uuid)})
            self.add_event(EVENT_TYPE_AUDIT, message, extra=extra,
                           suppress_event_logging=True)
        else:
            self.add_event(EVENT_TYPE_AUDIT, message, extra=extra)

    def _event_admission_over_limit(self, location, result):
        """Record that a ground-truth placement write exceeded a guard."""
        self.log.with_fields({
            'node': location,
            'failing_stage': result['failing_stage'],
            'dimensions': result['dimensions']}).warning(
                'Recording a placement which exceeds the capacity guard')
        message = 'placement recorded despite exceeding capacity guard'
        self.add_event(
            EVENT_TYPE_AUDIT, message,
            extra={
                'node': location,
                'failing_stage': result['failing_stage'],
                # Empty here in practice -- what a ground-truth write
                # is recorded past is a node's guard, and a claim over
                # its ceiling is _event_claim_over_limit()'s event --
                # but routed through the same helper as the refusals so
                # the rule is read off one function rather than
                # depending on a stage never arriving here.
                'claim_dimensions': tenant_claim_dimensions(
                    result['failing_stage'], result['dimensions'])
            }, suppress_event_logging=True)
        self._event_denial_figures(message, location, result)

    def _event_claim_over_limit(self, location, result):
        """Record that a placement drew a namespace past its claim.

        Distinct from _event_admission_over_limit() in every respect that
        matters to a reader: that one says a *ground-truth* write was
        forced past a *node's* capacity guard, this one says a placement
        was accounted against its *namespace's* claim and that claim is
        now over the limits the namespace declared. The messages and the
        ``extra`` keys differ so a log consumer never has to guess which
        happened.

        Deliberately not ``log_as_error``, and that stays true now that
        a claim ceiling is enforced. Enforcement refuses the create
        which would take a namespace over, so the one placement still
        able to reach here is an *unguarded* one: a ground-truth writer
        -- the cleaner, or startup reconciliation -- recording where a
        libvirt domain already is, which clears every guard because a
        guard cannot refuse reality and leaving the ledger wrong would
        be strictly worse. (A move reaches neither this event nor the
        guard: it changes node and never namespace, so it charges
        nothing on the namespace side and there is no read-back for it
        to report.) So this is still the right shape for the fact it
        records -- a warning, loud enough to find and to size a claim
        against, about a placement nobody asked permission for.

        This instance's own event above is left exactly as it was (G2).
        In addition, the same facts are recorded against the
        *namespace*, following the pattern
        ``NamespaceClaim.hard_delete()`` already established for its own
        "namespace claim deleted, capacity returned" event
        (``namespace_claim.py:415-420``): "what happened to my
        namespace's capacity" is a question that outlives any one
        instance's placement, so a calibration record an operator builds
        from a namespace's events should not have to also enumerate
        every instance that ever drew the claim down.

        Both events carry the claim's own uuid in ``extra`` as
        ``claim``, which the admission reply now returns
        (``AdmitPlacementResult['claim_uuid']``): it is the uuid of the
        claim the placement was actually charged against, read from
        inside the admission transaction. A namespace holds only one
        active claim at a time, so on its own the namespace name looks
        like enough -- but an operator who grows a claim by
        delete-and-create rather than update leaves a namespace trail
        spanning several claims, and that is exactly the shape G2 exists
        to make legible. Empty when nothing was charged, so a reader
        tests for the name rather than for a value.

        The instance uuid is carried on the namespace copy as well: what
        the namespace's event trail cannot say on its own is *which
        placement* went over, and it is what pairs the namespace event
        with the instance's own.

        The namespace copy suppresses its own Loki echo
        (``suppress_event_logging=True``): the instance-side event above
        is unsuppressed and is already the loud, find-it-in-the-log-
        stream copy of this fact. This second write exists so the fact
        is durably queryable from the namespace's own events, not to
        double the alert volume for one occurrence -- the same reasoning
        ``namespace_claim.py:415-420`` gives for suppressing its own
        copy. Neither gate touches the authoritative MariaDB write.
        """
        self.log.with_fields({
            'node': location,
            'namespace': self.namespace,
            'claim_dimensions': result['claim_dimensions']}).warning(
                'Placement admitted over the namespace capacity claim')
        self.add_event(
            EVENT_TYPE_AUDIT,
            'placement admitted over namespace capacity claim',
            extra={
                'node': location,
                'namespace': self.namespace,
                'claim': result['claim_uuid'],
                'claim_dimensions': result['claim_dimensions']
            })
        eventlog.add_event(
            EVENT_TYPE_AUDIT, 'namespace', self.namespace,
            'placement admitted over namespace capacity claim',
            extra={
                'instance': str(self.uuid),
                'node': location,
                'namespace': self.namespace,
                'claim': result['claim_uuid'],
                'claim_dimensions': result['claim_dimensions']
            }, suppress_event_logging=True)

    def place_instance(self, location, enforce=True, enforce_demand=True,
                       hold_uuid=''):
        """Place this instance on a node, claiming its capacity to do so.

        The placement attribute, the capacity counters and the
        INSTANCE_LOCATION reference rows are written by a single
        database transaction (D1), so a placement can no longer be
        recorded without the capacity it consumes, and two concurrent
        placements cannot both take the last slot on a node.

        ``enforce`` is True for the scheduler-driven callers, where
        a denial is a genuine reschedule and raises
        CapacityAdmissionDenied so the caller can walk to its next
        candidate. It is False for the ground-truth writers -- the
        cleaner and the startup reconciliation -- which record where a
        libvirt domain already is: a guard cannot refuse reality, and
        refusing to record it would leave the ledger wrong, which is
        strictly worse. Those writers get a loud event instead.

        ``enforce_demand=False`` waives only the D13 demand feedforward
        clause, keeping every real capacity dimension guarded. It is for
        a walker's second pass after a first walk admitted nowhere and
        was refused somewhere on demand alone: demand exists to spread
        bursts across nodes, and when there is no quieter node to
        spread to it must not refuse a cluster whose real capacity is
        free (the smoke CI single-node lockout of 2026-08-14).

        ``hold_uuid`` names a shape this instance's namespace has
        already booked on ``location``, which this placement consumes:
        the room moves out of the node's booked counters as it moves
        into its used ones rather than being charged twice, so an
        allocation dimension cannot refuse the create on the one node
        its holder reserved for it. A denial carrying the ``hold``
        failing stage means the booking was gone by the time the
        transaction ran -- taken by another create, moved, shrunk or
        released with its claim. That is not a capacity refusal, and the
        caller's next move is this same node with no booking, where
        ordinary room may well admit it.
        """
        with self.get_lock_attr('placement', 'Instance placement'):
            # We don't write unchanged things to the database
            #
            # _db_get_attribute() can return the dict an enclosing
            # attribute_memo() block is caching, so the proposed
            # placement is built on a copy. Mutating in place would let a
            # denial -- which writes nothing -- still leave that memo (and
            # anything else holding the same dict) reading the refused
            # node with a bumped attempt count.
            placement = copy.deepcopy(self.placement)
            old_location = placement.get('node')
            if old_location == location:
                # This early-out means place_instance() is not a repair
                # path: an instance whose attribute already names this
                # node but which is missing its INSTANCE_LOCATION row
                # (and so its capacity charge) is left as-is here. The
                # queues daemon's restore_instances() owns that repair,
                # via _reconcile_placement() precisely because it cannot
                # go through this method.
                return

            placement['node'] = location
            placement['placement_attempts'] = placement.get(
                'placement_attempts', 0) + 1
            # A placement which is admitted is no longer refused, so the
            # stage of the refusal before it does not outlive it.
            placement.pop(self.REFUSAL_STAGE_KEY, None)
            if hold_uuid:
                # Recorded before the admission rather than after it,
                # because the RPC writes this attribute itself from the
                # bytes handed to it below. A denial writes nothing --
                # the dict is a copy for exactly that reason -- so a
                # refused consumption leaves no claim to have consumed
                # anything. A placement which consumed nothing leaves
                # any value already there alone: moving an instance does
                # not hand its booking back, so the booking it holds
                # stays recorded against it.
                placement[self.CONSUMED_HOLD_KEY] = hold_uuid

            result = self._admit_placement(
                location, old_location or '', placement, enforce,
                enforce_demand, hold_uuid=hold_uuid)

            if not result['success']:
                # The database could not be reached, or refused the
                # write for a reason which is not a capacity denial.
                # This is not "the cluster is full", so it must not read
                # as one to a caller walking candidate nodes.
                self.log.with_fields({
                    'node': location,
                    'error': result['error']}).error(
                        'Instance placement write failed')
                self.add_event(
                    EVENT_TYPE_AUDIT, 'instance placement write failed',
                    extra={'node': location, 'error': result['error']},
                    log_as_error=True)
                if enforce:
                    raise exceptions.WriteException(
                        f'could not place instance {self.uuid} on '
                        f'{location}: {result["error"]}')
                return

            if not result['admitted']:
                # Two events for one refusal, for the reason
                # _event_denial_figures() gives: this is the admission
                # which refused, so this is where the guard's working is
                # known, and the instance's event log is read by the
                # namespace that owns the instance. The node, the stage
                # and -- where a claim refused -- that claim's own
                # figures go to the instance; the node and cluster
                # figures go to the node that refused (issue 5111).
                #
                # The claim rides along on both for the same reason the
                # over-limit events above carry it: a namespace grown by
                # delete-and-create rather than by update leaves a trail
                # spanning several claims, and "which claim refused
                # this" is not answerable from the namespace name alone.
                # Empty on a node or cluster denial, which has no claim
                # to name, so a reader tests for the name. It is on the
                # tenant's copy because a namespace's own ceiling is its
                # own data -- claim_capacity_error() already names it in
                # the 403 body, so the record the instance carries and
                # the refusal the client reads stay the same fact
                # (issue 4568).
                denial_message = 'instance placement denied'
                self.add_event(
                    EVENT_TYPE_AUDIT, denial_message,
                    extra={
                        'node': location,
                        'failing_stage': result['failing_stage'],
                        'claim': result['claim_uuid'],
                        # The claim's own figures, where a claim is what
                        # refused: the namespace's limit, usage, request
                        # and shortfall, which claim_capacity_error()
                        # already returns to the caller. Empty for a
                        # node or cluster denial, whose figures are the
                        # cluster's shape -- see
                        # tenant_claim_dimensions().
                        'claim_dimensions': tenant_claim_dimensions(
                            result['failing_stage'], result['dimensions']),
                        'enforce': enforce
                    }, suppress_event_logging=True)
                self._event_denial_figures(
                    denial_message, location, result,
                    extra={
                        'claim': result['claim_uuid'],
                        'enforce': enforce
                    })
                if not enforce:
                    # _admit_placement() retries a denial unguarded, so
                    # the only way here is the retry's own key-only
                    # UPDATE matching nothing: the capacity row vanished
                    # between the probe and the write (the reconciler
                    # dropped a node which stopped being a schedulable
                    # hypervisor mid-pass). That is a benign abort, not
                    # a capacity denial, and a ground-truth writer has
                    # no candidate to walk to -- raising would abort the
                    # rest of the caller's pass. Nothing was written;
                    # the next cleaner pass retries.
                    return
                raise exceptions.CapacityAdmissionDenied(
                    result['failing_stage'], result['dimensions'],
                    result['claim_uuid'])

            # The RPC wrote the placement column behind this object's
            # back, so do what _db_set_attribute() would have done
            # around that write: drop any memo of the attributes row so
            # an enclosing attribute_memo() block cannot keep serving
            # the pre-placement value, and log the mutation event.
            self.__attribute_memo = None
            self._log_attribute_mutation('placement', placement)

            # The drawn-down amounts come from the same property the
            # release path reports (G4), rather than from self.cpus and
            # self.memory directly: it is the triple _admit_placement()
            # handed the RPC, so the two halves of the ledger cannot
            # disagree about what any of the three names mean. Disk in
            # particular is the summed *virtual* size of the disk spec,
            # which is not a static value a reader could recompute.
            cpus, memory_mb, disk_gb = self._capacity_claim
            # What the instance drew down is the instance's own; what
            # the node's counters stand at afterwards, and what it is
            # forecast to want, are the node's -- see
            # _event_node_figures().
            self._event_node_figures(
                'instance placed', location,
                {
                    'node': location,
                    'previous_node': old_location,
                    'placement_attempts': placement['placement_attempts'],
                    'enforce': enforce,
                    'enforce_demand': enforce_demand,
                    'cpus': cpus,
                    'memory_mb': memory_mb,
                    'disk_gb': disk_gb,
                },
                {
                    'node_used_cpus': result['node_used_cpus'],
                    'node_used_memory_mb': result['node_used_memory_mb'],
                    'node_used_disk_gb': result['node_used_disk_gb'],
                    'node_expected_demand': result['node_expected_demand']
                })

            if result['unguarded']:
                # A node whose capacity row the reconciler has not
                # created yet admits without a guard rather than
                # refusing every create mid-upgrade. The reason says
                # which of the two fail-opens this was: one unsized
                # node, or a cluster the reconciler has never reached,
                # where every node fails open at once (issue 4087).
                fields = {
                    'node': location,
                    'reason': result['unguarded_reason']
                }
                self.log.with_fields(fields).warning(
                    'Instance placed without a capacity guard')
                self.add_event(
                    EVENT_TYPE_AUDIT, 'instance placed without capacity guard',
                    extra=fields)

            if result['clamped']:
                # A counter would have gone negative releasing the old
                # node's share, which means the ledger and ground truth
                # had already diverged. The reconciler repairs it.
                # 'clamps' names the counter(s) that drifted and by how
                # much per dimension; empty means an sf-database
                # predating the detail, not that nothing drifted
                # (issue 4050).
                self.log.with_fields({
                    'node': location,
                    'previous_node': old_location,
                    'clamps': result['clamps']}).warning(
                        'Capacity counter clamped at zero during placement')
                self._event_node_figures(
                    'capacity counter clamped at zero', location,
                    {'node': location, 'previous_node': old_location},
                    {'clamps': result['clamps']})

    def place_on_candidates(self, candidates, refusal_message, *,
                            namespace, shape, log_targets=None, hold=''):
        """Walk an ordered candidate list, claiming the first that admits.

        ``find_candidates()`` filters against a metrics snapshot up to a
        minute stale, so its ordered list is a preference, not a
        decision: the guarded capacity claim inside ``place_instance()``
        is what actually admits the instance, and a refusal there means
        another placement took the slot in between. So walk the list,
        calling ``place_instance()`` on each candidate until one takes
        the instance.

        Returns ``(chosen, denials)``: the admitting node uuid (or
        ``None`` when every candidate was refused), and a fresh dict of
        the per-candidate refusals ``{node: {failing_stage, dimensions,
        claim, demand_only}}``. The caller reads ``denials`` for its own
        exhaustion handling -- the per-candidate stages, the claim which
        refused and the refused count -- so it is built here and
        returned rather than passed in, which keeps the demand re-walk
        below keyed on this call's own denials alone.

        Each refusal is evented against ``log_targets`` with
        ``refusal_message`` -- the one audit message that differs between
        the create path and the start redirect. ``log_targets`` is the
        ordered list of objects the event is recorded against, and
        defaults to ``[self]`` (the create path events the instance
        alone); the start redirect passes ``[operation, instance]`` to
        event both. That event names the node and the stage; the same
        refusal is evented a second time against the node itself,
        carrying the dimensions, because an instance's event log is read
        by its namespace and a node's is not (see
        ``tenant_denial_extra()``).

        Only ``self.place_instance()`` and ``self.uuid`` are read from
        ``self`` here, which a preflight test double relies on; reading
        any other attribute would break that double. ``namespace`` and
        ``shape`` are therefore arguments and not reads: they are what
        resolving this namespace's bookings needs, and ``shape`` is the
        ``_capacity_claim`` triple the admission itself charges, so a
        booking cannot be matched against one size and drawn down
        against another.

        Before the walk, the namespace's unconsumed bookings are
        resolved against the candidate list and the list is reordered so
        the candidates carrying one are walked first (see
        ``hold_ordered_candidates()``). The resolution happens once and
        both passes walk the same reordered list: the demand waiver
        changes nothing about which bookings exist or which nodes carry
        them, and walking the original order on the second pass would
        place a held create on a booking-free node while its own booking
        sat unused on a node that had only been refused on demand. A
        namespace with nothing booked walks the list it was given, in
        the order it was given.

        A candidate whose booking was taken between the resolution and
        the guarded UPDATE is **appended to the end of the walk** and
        the walk carries on. It still gets an attempt with no booking,
        but only after every node the ranker preferred: the reorder
        promoted it above that preference on the strength of a booking
        which has now gone, and the ranker's spread away from the most
        committed nodes is deliberate (shakenfist#3937). It is appended
        at most once, which an attempt carrying no booking cannot need
        anyway -- with nothing to take there is no race to lose.

        Such a lost booking is deliberately **not** recorded in
        ``denials``: that dict means "why this candidate refused the
        instance", its callers decide the published refusal by
        inspecting every entry, and its length is the refused count a
        507 reports. A lost booking is a retry signal rather than a
        refusal, and the admission gives it a failing stage of its own
        so the two can be told apart. A capacity denial on an attempt
        which did carry a booking is an ordinary denial and is recorded
        like any other.

        ``WriteException`` is deliberately not caught here: an
        unreachable database is not a full cluster, and asking the next
        node would only get the same unanswerable question, so it
        propagates to the caller, which tells the two apart. The
        bookings read above is not caught either, and for a stronger
        reason: proceeding without it would silently turn a held create
        into an unheld one and discard the guarantee its holder paid
        for.

        If the first pass admits nowhere and at least one candidate was
        refused on the demand feedforward alone, a second pass re-walks
        with that clause waived (``enforce_demand=False``): the demand
        term spreads correlated bursts across nodes and is not a capacity
        bound, so when there is no quieter node to spread to it must not
        fail a placement the cluster has real capacity for (the smoke CI
        single-node lockout of 2026-08-14).

        ``hold`` is a booking the caller has already resolved and asked
        for by name, and it changes three things about the walk. No
        bookings are resolved here, so the one named is the only one this
        placement can consume and another booking on the same node is
        not a fallback. Exactly one candidate may be given -- the node
        that booking sits on, which the caller has checked is a
        candidate -- because a booking promises a shape on a node and
        there is nowhere else to walk to. And a lost take is **not**
        retried without the booking: an unheld placement is not what a
        caller naming a booking asked for, and falling back to one
        silently is precisely what naming it exists to refuse. So the
        lost take is recorded in ``denials`` under the stage the
        admission gave it, which is the exception to the paragraph
        above: with no retry to absorb it, the caller is the only thing
        left that can answer it, and the stage is what tells it apart
        from a node that was genuinely short of room.
        """
        if log_targets is None:
            log_targets = [self]
        denials = {}

        if hold:
            if len(candidates) != 1:
                # A caller which pinned the walk to a booking and then
                # offered several nodes has lost track of which node the
                # booking is on. Raised rather than taking the first,
                # because every answer here is a guess and one of them
                # would try to consume the same booking on a node it was
                # never booked on.
                raise ValueError(
                    'a named hold pins the walk to the one node it is '
                    'booked on, so exactly one candidate may be given')
            holds = {candidates[0]: hold}
        else:
            # Reduced to the uuid each attempt consumes by: the walk
            # names a booking and nothing here reads its size. The
            # scheduler's pre-filter is the caller which needs the rest
            # of the row -- see best_fit_holds().
            holds = {node: row['uuid'] for node, row
                     in best_fit_holds(namespace, shape, candidates).items()}
        walk_order = hold_ordered_candidates(candidates, holds)

        def walk(enforce_demand):
            # A queue rather than a for loop, because a lost booking
            # appends to it mid-walk. Each entry carries the booking its
            # attempt will try to consume, so an appended retry is
            # recognisably the unheld one and cannot be sent round again
            # to take a booking that has already gone.
            queue = [(candidate, holds.get(candidate, ''))
                     for candidate in walk_order]
            requeued = set()
            index = 0
            while index < len(queue):
                candidate, hold_uuid = queue[index]
                index += 1
                try:
                    # An attempt with no booking makes the call it has
                    # always made: the keyword is passed only when there
                    # is something to consume, so nothing about the walk
                    # a namespace without bookings takes has changed.
                    consuming = {'hold_uuid': hold_uuid} if hold_uuid else {}
                    self.place_instance(
                        candidate, enforce_demand=enforce_demand,
                        **consuming)
                    return candidate
                except exceptions.CapacityAdmissionDenied as e:
                    if e.failing_stage == HOLD_DENIAL_STAGE and not hold:
                        # Not a refusal, so not a denial: the node said
                        # nothing about its room. Queued for one attempt
                        # without the booking, behind every candidate
                        # the ranker preferred. A booking the caller
                        # named is the other case and falls through to
                        # be recorded, because there is no unheld retry
                        # for it to be a retry signal for.
                        if candidate not in requeued:
                            requeued.add(candidate)
                            queue.append((candidate, ''))
                        add_event_multi(
                            EVENT_TYPE_AUDIT, log_targets,
                            'candidate shape hold was already taken, '
                            'retrying the candidate last without it',
                            extra={
                                'node': candidate,
                                'hold': hold_uuid,
                                'enforce_demand': enforce_demand,
                            })
                        continue
                    denials[candidate] = {
                        'failing_stage': e.failing_stage,
                        'dimensions': e.dimensions,
                        # Paired with this candidate's dimensions, never
                        # merged across candidates: the uuid comes from
                        # the row the guarded UPDATE named and the
                        # numbers from a read taken after that
                        # transaction rolled back, so only the pair from
                        # one denial is known to describe one claim.
                        'claim': e.claim_uuid,
                        'demand_only': e.demand_only,
                    }
                    # Two events for one refusal, because they have
                    # different audiences. log_targets includes the
                    # instance, whose event log its namespace reads, so
                    # it gets the node, the stage, and the dimensions
                    # only where the stage is the namespace's own claim
                    # -- a node or cluster denial's dimensions are the
                    # candidate's own capacity figures, or the cluster's
                    # totals net of every namespace's claims. Those go
                    # to the node that refused, where only an
                    # administrator can read them (issue 5111), and
                    # tenant_claim_dimensions() is the one place that
                    # decides which is which. The node uuid stays on the
                    # tenant's copy because the filter pipeline in front
                    # of this walk already events its candidate lists
                    # against the same instance, so withholding it here
                    # would withhold nothing while costing a tenant the
                    # trace of which node took their instance.
                    #
                    # The node's copy below is the one which keeps the
                    # Loki echo, so one refusal is still one line on the
                    # log stream and it is the line with the figures on
                    # it -- see _event_denial_figures(), which splits
                    # the admission's own denial event the same way.
                    add_event_multi(
                        EVENT_TYPE_AUDIT, log_targets, refusal_message,
                        extra={
                            'node': candidate,
                            'failing_stage': e.failing_stage,
                            'claim_dimensions': tenant_claim_dimensions(
                                e.failing_stage, e.dimensions),
                            'enforce_demand': enforce_demand,
                        }, suppress_event_logging=True)
                    add_event_multi(
                        EVENT_TYPE_AUDIT,
                        [(ObjectType.NODE, candidate)], refusal_message,
                        extra={
                            'instance': str(self.uuid),
                            'failing_stage': e.failing_stage,
                            'dimensions': e.dimensions,
                            'enforce_demand': enforce_demand,
                        })
            return None

        chosen = walk(True)
        if chosen is None and any(
                d['demand_only'] for d in denials.values()):
            # Set level, for the reason tenant_denial_extra() gives:
            # the denials dict is the guard's working, and the candidate
            # list is which nodes exist. Each denial's own detail is
            # already evented against the node that refused.
            add_event_multi(
                EVENT_TYPE_AUDIT, log_targets,
                'no candidate admitted and some refused on demand '
                'alone, waiving demand guard',
                extra=tenant_denial_extra(denials))
            chosen = walk(False)
        return chosen, denials

    def enqueue_disk_fetches(self, target_node, priority, request_id=None,
                             artifact_event=None):
        """Enqueue an artifact fetch onto target_node for each disk image.

        Instance create assumes the image for every disk is already in the
        node-local image cache, so each placement decision must be paired
        with fetches targeting the chosen node. Returns the enqueued
        operations as a dependency list for the subsequent start operation.
        """
        # TODO(mikal): I would really like the target_node not to be set
        # here so that any node in the cluster could start downloading
        # this image ASAP. Unfortunately, image download is also comingled
        # with populating the local image cache for instance start at the
        # moment and I need to tease that apart first.
        fetch_dependencies = []
        for disk in self.disk_spec:
            disk_base = disk.get('base')
            if disk.get('blob_uuid'):
                url = f'{artifact.BLOB_URL}{disk["blob_uuid"]}'
            elif not util_general.noneish(disk_base):
                url = disk_base
            else:
                # Empty disk with no base image, no artifact fetch needed
                continue

            # By ownership, because the fetch this enqueues ends in
            # add_index: url is either a blob we already resolved, or a URL
            # this instance's namespace was entitled to fetch.
            a = artifact.Artifact.owned_from_url_or_new(
                artifact.Artifact.TYPE_IMAGE, url, namespace=self.namespace)
            if artifact_event:
                a.add_event(EVENT_TYPE_AUDIT, artifact_event)

            op_type, op_uuid = afo_create_and_enqueue(
                self.namespace, url, self.uuid, [afo_tasks.image_fetch],
                priority, artifact_uuid=a.uuid, request_id=request_id,
                target_node=target_node)
            fetch_dependencies.append(
                dependency(op_type=op_type, op_uuid=op_uuid))

        return fetch_dependencies

    def enforced_deletes_increment(self):
        with self.get_lock_attr('enforced_deletes',
                                'Instance enforced deletes increment'):
            enforced_deletes = self.enforced_deletes
            enforced_deletes['count'] = enforced_deletes.get('count', 0) + 1
            self._db_set_attribute('enforced_deletes', enforced_deletes)
            return enforced_deletes['count']

    def update_power_state(self, state):
        with self.get_lock_attr('power_state', 'Instance power state update'):
            # We don't write unchanged things to the database
            dbstate = self.power_state
            if dbstate.get('power_state') == state:
                return False

            dbstate['power_state_previous'] = dbstate.get('power_state')
            dbstate['power_state'] = state
            dbstate['power_state_updated'] = time.time()
            self._db_set_attribute('power_state', dbstate)
            return True

    # NOTE(mikal): this method is now strictly the instance specific steps for
    # creation. It is assumed that the image sits in local cache already, and
    # has been transcoded to the right format. This has been done to facilitate
    # moving to a queue and task based creation mechanism.
    def create(self):
        self.state = self.STATE_CREATING

        # Ensure we have state on disk
        os.makedirs(self.instance_path, exist_ok=True)

        # Configure block devices, not including config drive creation which is
        # done in power_on().
        self._configure_block_devices()

        # A failed power on is judged below by the domain's state, as it
        # was before power_on() raised, so that create's error handling and
        # its event are unchanged.
        try:
            self.power_on()
        except exceptions.InstancePowerOnFailed:
            pass
        self._record_domain_xml()

        if self.is_powered_on():
            self.state = self.STATE_CREATED
        else:
            self.add_event(EVENT_TYPE_AUDIT, 'instance failed to power on')
            self.enqueue_delete_due_error('instance failed to power on')

    def _delete_on_hypervisor(self):
        if config.ARCHIVE_INSTANCE_CONSOLE_DURATION > 0:
            self.archive_console_log()

        for disk in self.block_devices.get('devices', []):
            if 'blob_uuid' in disk and disk['blob_uuid']:
                # Mark files we used in the image cache as recently used so that
                # they linger a little for possible future users.
                cached_image_path = util_general.file_permutation_exists(
                    os.path.join(config.STORAGE_PATH,
                                 'image_cache', disk['blob_uuid']),
                    ['iso', 'qcow2'])
                if cached_image_path:
                    pathlib.Path(cached_image_path).touch(exist_ok=True)

        # A domain which power_off() could not stop is still running on
        # these disks, so its failure ends the delete here: the disks and
        # the domain definition stay, and delete() skips the global half,
        # so placement is not released for a guest which still holds its
        # memory and CPU. The cleaner escalates a delete-wait instance's
        # running domain and enqueues the delete again once it has stopped.
        try:
            self.power_off()
        except exceptions.InstancePowerOffFailed:
            raise
        except Exception as e:
            util_exceptions.ignore_exception(
                f'instance delete power off {self}', e)

        try:
            nvram_path = os.path.join(self.instance_path, 'nvram')
            if os.path.exists(nvram_path):
                os.unlink(nvram_path)

            with util_libvirt.LibvirtConnection() as lc:
                inst = lc.get_domain_from_sf_uuid(self.uuid)
                if inst:
                    inst.undefine()
        except Exception as e:
            util_exceptions.ignore_exception(
                f'instance delete domain {self}', e)

        with util_general.RecordedOperation('delete disks', self):
            try:
                if os.path.exists(self.instance_path):
                    shutil.rmtree(self.instance_path)
            except Exception as e:
                util_exceptions.ignore_exception(
                    f'instance delete disks {self}', e)

    def _delete_globally(self):
        # Remove all blob references from this instance
        mariadb.remove_all_references_from(ObjectType.INSTANCE, self.uuid)

        self.deallocate_instance_ports()

        # Give this instance's capacity back and drop its placement
        # references. This is where the reconciler's ground truth
        # stops counting the instance -- it excludes instances in state
        # deleted, which is set at the end of this method -- so the
        # explicit decrement belongs here rather than at hard delete.
        # An instance which never placed has nothing to release.
        placement_node = self.placement.get('node')
        if placement_node:
            self._release_placement(placement_node)

        # Find any agent operations for this instance and remove them
        for agentop in AgentOperations(
                [partial(agent_instance_filter, self)],
                suppress_failure_audit=True):
            agentop.delete()

        if self.state.value.endswith(f'-{self.STATE_ERROR}'):
            self.state = self.STATE_ERROR
        else:
            self.state = self.STATE_DELETED

    def delete(self, global_only=False):
        """Delete this instance.

        global_only=True skips the hypervisor-local teardown (power off,
        libvirt undefine, nvram and disk removal) and performs only the
        cluster-wide bookkeeping. Callers pass it when the hosting node is
        gone, so the local paths on the node running this code belong to a
        different machine and must not be touched.

        Raises InstancePowerOffFailed if the domain could not be stopped,
        before removing its disks or releasing its placement.
        """
        if not global_only:
            self._delete_on_hypervisor()
        self._delete_globally()

    def _release_placement(self, node_uuid=''):
        """Return this instance's capacity and drop its placement rows.

        An empty ``node_uuid`` releases wherever the instance's
        placement references point, which is what the sweep in
        hard_delete() wants: it knows the instance rather than its node.
        A named node *filters* those references rather than replacing
        them, so a repeat call is a no-op in either form -- which matters
        here, because the node name comes from the ``placement``
        attribute, which is never cleared, and an instance which
        ends in state ``error`` passes delete()'s re-entrancy guard on
        every subsequent delete attempt.
        """
        cpus, memory_mb, disk_gb = self._capacity_claim
        result = mariadb.release_instance_placement(
            str(self.uuid), self.namespace, cpus, memory_mb, disk_gb,
            node_uuid=node_uuid)

        if not result['success']:
            # An instance on its way to state deleted tolerates a failed
            # release: the reconciler's ground truth excludes deleted
            # instances, so the counters are recomputed within one pass,
            # and hard_delete() releases again as a backstop. An instance
            # whose state ends in -error goes to state error instead
            # (_delete_globally()'s final branch), stays in ground truth,
            # and keeps its placement row until hard delete -- only that
            # case is a genuine error.
            extra = {'node': node_uuid, 'error': result['error']}
            if self.state.value.endswith(f'-{self.STATE_ERROR}'):
                self.log.with_fields(extra).error(
                    'Instance placement release failed')
                self.add_event(
                    EVENT_TYPE_AUDIT, 'instance placement release failed',
                    extra=extra, log_as_error=True)
            else:
                self.log.with_fields(extra).warning(
                    'Instance placement release failed; capacity will be '
                    'recomputed by the next reconciler pass')
                self.add_event(
                    EVENT_TYPE_AUDIT, 'instance placement release failed',
                    extra=extra)
            return result

        if result['clamped']:
            # A counter would have gone negative, so the ledger and
            # ground truth had already diverged. The reconciler repairs
            # it within a pass; record that it happened, and what:
            # 'clamps' names each counter that drifted -- the namespace
            # claim, the cluster unclaimed sums, or a node uuid, which
            # need not be the node_uuid argument -- with the observed
            # per-dimension shortfall. Empty means an sf-database
            # predating the detail, not that nothing drifted
            # (issue 4050).
            self.log.with_fields({
                'node': node_uuid,
                'clamps': result['clamps']}).warning(
                    'Capacity counter clamped at zero during placement '
                    'release')
            # Addressed to the node the reply named counters for, as the
            # release event below is and for the same reason: the
            # hard_delete() sweep passes no node_uuid because it knows
            # the instance rather than its node, and addressing the
            # drift record to the argument alone would drop the clamps
            # entirely on exactly the path which most needs them -- a
            # deleted instance's ledger residue, with only a log line
            # left to say the ledger drifted.
            clamp_node = result['counters_node_uuid'] or node_uuid
            self._event_node_figures(
                'capacity counter clamped at zero', clamp_node,
                {'node': node_uuid or result['counters_node_uuid'],
                 'released': result['released']},
                {'clamps': result['clamps']})

        if result['released']:
            # The other half of the placement ledger, in the vocabulary
            # the 'instance placed' event above already uses (G4): what
            # was given back, and what the node's counters stand at
            # afterwards. Without them the ledger is auditable from
            # events going up and not coming down.
            #
            # ``node`` falls back to the node the RPC actually released
            # from, because the sweep in hard_delete() passes an empty
            # node_uuid on purpose -- it knows the instance rather than
            # its node -- and an event naming no node is unreadable. The
            # counters are reported only when the reply named a node for
            # them: an absent capacity row or a release spanning
            # two nodes reports zeroes that would otherwise read as "the
            # node now holds nothing". The counters are the node's own
            # half for the same reason 'instance placed' splits -- see
            # _event_node_figures() -- and are addressed to the node the
            # reply named them for, which need not be node_uuid.
            figures = {}
            if result['counters_node_uuid']:
                figures = {
                    'node_used_cpus': result['node_used_cpus'],
                    'node_used_memory_mb': result['node_used_memory_mb'],
                    'node_used_disk_gb': result['node_used_disk_gb'],
                    'node_expected_demand': result['node_expected_demand']
                }
            self._event_node_figures(
                'instance placement released',
                result['counters_node_uuid'],
                {
                    'node': node_uuid or result['counters_node_uuid'],
                    'cpus': cpus,
                    'memory_mb': memory_mb,
                    'disk_gb': disk_gb
                },
                figures)

        return result

    def hard_delete(self):
        _uuid = self.uuid if isinstance(self.uuid, UUID) else UUID(self.uuid)

        # Release any capacity this instance still holds and remove any
        # INSTANCE_LOCATION references targeting it. _delete_globally()
        # releases on the normal path, but this backstop covers the
        # cases it can miss (node row gone, placement lost, or a partial
        # earlier delete) so a hard-deleted instance can never linger in
        # a node's instance list. It runs before the attribute and
        # static rows are deleted because the release needs this
        # instance's cpus, memory and disk spec to know how much to give
        # back. A double release moves no counter -- the reference rows
        # are the only record of a charge -- but it is not a no-op: a
        # hold this instance consumed is given back to its claim as
        # unconsumed even with no reference row left, because the hold
        # row names the instance itself and a booking pointing at a
        # hard-deleted instance can never be spent again.
        self._release_placement()

        mariadb.delete_instance_attributes(_uuid)
        mariadb.delete_instance(_uuid)
        super().hard_delete()

    def _allocate_console_port(self, consumed):
        """Allocate a single free port on this node.

        The caller passes 'consumed', a set of ports which must not be
        chosen; the chosen port is added to it, so repeated calls with
        the same set never return the same port twice. The bound probe
        socket is returned alongside the port and must be held open by
        the caller until the allocation is persisted, so that
        concurrent allocations on this node cannot select the same
        port.
        """
        while True:
            port = random.randint(30000, 50000)
            if port in consumed:
                continue
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                # Bind to verify the port is available locally.
                s.bind(('0.0.0.0', port))
            except OSError:
                LOG.with_fields({'instance_uuid': self.uuid, 'port': port}).info(
                    'Collided with in use port, selecting another')
                consumed.add(port)
                s.close()
                continue
            consumed.add(port)
            return port, s

    def allocate_instance_ports(self):
        with self.get_lock_attr('ports', 'Instance port allocation'):
            if self.ports:
                return

            # Each draw must exclude its siblings as well as the ports
            # of instances already placed on this node -- the sibling
            # draws are invisible to get_consumed_ports_for_node()
            # until self.ports is written below (issue 3897, where
            # vdi_port and vdi_tls_port collided and libvirt refused
            # to reserve the port twice).
            consumed = set(mariadb.get_consumed_ports_for_node(
                config.NODE_UUID))

            names = ['console_port', 'vdi_port']
            if self.video['vdi'].startswith('spice'):
                names.append('vdi_tls_port')

            p = {}
            sockets = []
            try:
                for name in names:
                    p[name], s = self._allocate_console_port(consumed)
                    sockets.append(s)
                self.ports = p
            finally:
                for s in sockets:
                    s.close()

    def deallocate_instance_ports(self):
        self._db_set_attribute('ports', None)

    def _configure_block_devices(self):
        with self.get_lock_attr(
                'block_devices', 'Initialize block devices'):
            # Create block devices if required
            block_devices = self.block_devices
            if not block_devices:
                block_devices = self._initialize_block_devices()

            # Create an empty config drive file as a place holder here until we
            # get to power on
            if self.configdrive == 'openstack-disk':
                disk_path = os.path.join(self.instance_path,
                                         block_devices['devices'][1]['path'])
                pathlib.Path(disk_path).touch(exist_ok=True)

            # Prepare disks. A this point we have a file for each blob in the image
            # cache at a well known location (the blob uuid with .qcow2 appended).
            if not block_devices['finalized']:
                modified_disks = []
                for disk in block_devices['devices']:
                    disk['source'] = "<source file='%s'/>" % disk['path']
                    disk['source_type'] = 'file'

                    # All disk bases must have an associated blob, force that
                    # if an image had to be fetched from outside the cluster.
                    disk_base = None
                    if disk.get('blob_uuid'):
                        disk_base = f'{artifact.BLOB_URL}{disk["blob_uuid"]}'
                    elif disk.get('base') and not util_general.noneish(disk.get('base')):
                        a = artifact.Artifact.from_url(
                            artifact.Artifact.TYPE_IMAGE, disk['base'],
                            namespace=self.namespace, create_if_new=True)
                        mri = a.most_recent_index

                        if 'blob_uuid' not in mri:
                            raise exceptions.ArtifactHasNoBlobs(
                                f'Artifact {a.uuid} of type {a.artifact_type} '
                                'has no versions')

                        disk['blob_uuid'] = mri['blob_uuid']
                        disk_base = f'{artifact.BLOB_URL}{disk["blob_uuid"]}'

                    if disk_base:
                        cached_image_path = util_general.file_permutation_exists(
                            os.path.join(config.STORAGE_PATH, 'image_cache',
                                         disk['blob_uuid']),
                            ['iso', 'qcow2'])
                        if not cached_image_path:
                            raise exceptions.ImageMissingFromCache(
                                f'Image {disk["blob_uuid"]} is missing')

                        try:
                            cd = pycdlib.PyCdlib()
                            cd.open(cached_image_path)
                            disk['present_as'] = 'cdrom'
                        except Exception:
                            pass

                        if disk.get('present_as', 'cdrom') == 'cdrom':
                            # There is no point in resizing or COW'ing a cdrom
                            disk['path'] = disk['path'].replace(
                                '.qcow2', '.raw')
                            disk['type'] = 'raw'
                            disk['snapshot_ignores'] = True
                            util_general.link(cached_image_path, disk['path'])

                            # qemu does not support removable media on virtio buses. It also
                            # only supports one IDE bus. This is quite limiting. Instead, we
                            # use USB for cdrom drives, unless you've specified a bus other
                            # than virtio in the creation request.
                            if disk['bus'] == 'virtio':
                                disk['bus'] = 'usb'
                                disk['device'] = _get_disk_device(
                                    disk['bus'], LETTERS.find(disk['device'][-1]))

                        elif disk['bus'] == 'nvme':
                            # NVMe disks do not currently support a COW layer for the instance
                            # disk. This is because we don't have a libvirt <disk/> element for
                            # them and therefore can't specify their backing store. Instead we
                            # produce a flat layer here.
                            util_image.create_qcow2(
                                cached_image_path, disk['path'], disk_size=disk['size'])

                        else:
                            with util_general.RecordedOperation('create copy on write layer', self):
                                util_image.create_cow(
                                    cached_image_path, disk['path'], disk['size'])
                            self.log.with_fields(util_general.stat_log_fields(disk['path'])).info(
                                f'COW layer {disk["path"]} created')

                            # Record the backing store for modern libvirt. This requires
                            # walking the chain of dependencies. Backing chains only work
                            # for qcow2 images. The backing image should already have been
                            # transcoded as part of the image fetch process.
                            backing_chain = []
                            backing_uuid = disk['blob_uuid']
                            while backing_uuid:
                                self.log.with_fields(disk).with_fields({
                                    'backing_uuid': backing_uuid
                                }).info('traversing backing blob')
                                backing_path = os.path.join(
                                    config.STORAGE_PATH, 'image_cache',
                                    f'{backing_uuid}.qcow2')
                                backing_chain.append(backing_path)
                                backing_blob = blob.Blob.from_db(backing_uuid)
                                if not backing_blob:
                                    raise exceptions.BlobMissing(
                                        f'Backing blob {backing_uuid} is missing')
                                backing_uuid = backing_blob.depends_on

                            backing_chain.reverse()
                            self.log.with_fields(disk).with_fields({
                                    'backing_chain': backing_chain
                                }).info('resolved backing chain')

                            # The reader of this fragment lives beside the
                            # writer in util_libvirt, because the instance
                            # restore reads these paths back out of it to
                            # tell a backing file which is absent from one
                            # which is merely late.
                            disk['backing'] = util_libvirt.backing_store_xml(
                                backing_chain)

                    elif not os.path.exists(disk['path']):
                        util_image.create_blank(disk['path'], disk['size'])

                    # qemu does not support removable media on virtio buses.
                    # This check handles empty CDROMs (no base image). CDROMs
                    # with base images are handled earlier in the disk_base
                    # block.
                    if (disk.get('present_as') == 'cdrom'
                            and disk['bus'] == 'virtio'):
                        disk['bus'] = 'usb'
                        disk['device'] = _get_disk_device(
                            disk['bus'], LETTERS.find(disk['device'][-1]))

                    shutil.chown(disk['path'], 'libvirt-qemu', 'libvirt-qemu')
                    modified_disks.append(disk)

                block_devices['devices'] = modified_disks
                block_devices['finalized'] = True
                self._db_set_attribute('block_devices', block_devices)

                # The attribute is what instance_blob_usage() reads, so the
                # references have to agree with it. See
                # _record_disk_blob_references().
                self._record_disk_blob_references(block_devices)

    def _make_config_drive_openstack_disk(self, disk_path):
        """Create a config drive"""

        # NOTE(mikal): with a big nod at https://gist.github.com/pshchelo/378f3c4e7d18441878b9652e9478233f
        # NOTE: joliet_path and rr_name are independent arguments. Every file must give a joliet_path whose
        # basename equals its rr_name, and joliet_path must be unique, or guests that read the Joliet tree
        # (rather than Rock Ridge) silently get a wrong or missing file.
        iso = pycdlib.PyCdlib()
        iso.new(interchange_level=4,
                joliet=True,
                rock_ridge='1.09',
                vol_ident='config-2')

        # We're only going to pretend to do the most recent OpenStack version
        iso.add_directory('/openstack',
                          rr_name='openstack',
                          joliet_path='/openstack')
        iso.add_directory('/openstack/2017-02-22',
                          rr_name='2017-02-22',
                          joliet_path='/openstack/2017-02-22')
        iso.add_directory('/openstack/latest',
                          rr_name='latest',
                          joliet_path='/openstack/latest')

        # meta_data.json -- note that limits on hostname are imposed at the API layer
        md = json.dumps({
            'random_seed': base64.b64encode(os.urandom(512)).decode('ascii'),
            'uuid': str(self.uuid),
            'availability_zone': config.ZONE,
            'hostname': f'{self.name}.local',
            'launch_index': 0,
            'devices': [],
            'project_id': None,
            'name': self.name,
            'public_keys': {
                'mykey': self.ssh_key
            }
        }).encode('ascii')
        iso.add_fp(io.BytesIO(md), len(md), '/openstack/latest/meta_data.json;1',
                   rr_name='meta_data.json',
                   joliet_path='/openstack/latest/meta_data.json')
        iso.add_fp(io.BytesIO(md), len(md), '/openstack/2017-02-22/meta_data.json;2',
                   rr_name='meta_data.json',
                   joliet_path='/openstack/2017-02-22/meta_data.json')

        # user_data: we used to only write this if there was some user data
        # specified, but that reports a schema error with cloud-init like this:
        #
        # Cloud config schema errors: format-l1.c1: File None needs to begin
        # with "#cloud-config"
        if self.user_data:
            user_data = base64.b64decode(self.user_data)
        else:
            user_data = b'#cloud-config\n'

        iso.add_fp(io.BytesIO(user_data), len(user_data), '/openstack/latest/user_data',
                   rr_name='user_data',
                   joliet_path='/openstack/latest/user_data')
        iso.add_fp(io.BytesIO(user_data), len(user_data), '/openstack/2017-02-22/user_data',
                   rr_name='user_data',
                   joliet_path='/openstack/2017-02-22/user_data')

        # network_data.json
        nd = {
            'links': [],
            'networks': [],
            'services': []
        }

        detected_dns_servers = []
        have_default_route = False
        for iface in self.interfaces:
            # Interfaces without an IPv4 address contribute nothing to
            # network_data.json: they have no link metadata to publish, no
            # route to install, and no DNS resolver to advertise. Skip them
            # so the default-route and DNS branches below can safely assume
            # ``n`` is bound and ``nd['networks']`` is non-empty.
            if not iface.ipv4:
                continue

            devname = f'eth{iface.order}'
            nd['links'].append(
                {
                    'ethernet_mac_address': iface.macaddr,
                    'id': devname,
                    'name': devname,
                    'mtu': config.MAX_HYPERVISOR_MTU - 50,
                    'type': 'vif',
                    'vif_id': str(iface.uuid)
                }
            )

            n = network.Network.from_db(iface.network_uuid)
            nd['networks'].append(
                {
                    'id': f'{iface.network_uuid}-{iface.order}',
                    'link': devname,
                    'type': 'ipv4',
                    'network_id': str(iface.network_uuid)
                }
            )

            nd['networks'][-1].update({
                'ip_address': iface.ipv4,
                'netmask': str(n.netmask),
            })

            # NOTE(mikal): it is assumed that the default route should be on
            # the first interface specified that has an IPv4 address.
            if not have_default_route:
                nd['networks'][-1].update({
                    'routes': [
                        {
                            'network': '0.0.0.0',
                            'netmask': '0.0.0.0',
                            'gateway': str(n.router)
                        }
                    ]
                })
                have_default_route = True

            # Do we have a DNS server?
            router_as_string = str(n.router)
            if n.provide_dns and router_as_string not in detected_dns_servers:
                nd['services'].append({
                    'address': router_as_string,
                    'type': 'dns',
                    'search': [f'{self.namespace}.{config.ZONE}']
                })
                detected_dns_servers.append(router_as_string)

        if not detected_dns_servers:
            nd['services'].append({
                'address': config.DNS_SERVER,
                'type': 'dns'
            })

        nd_encoded = json.dumps(nd).encode('ascii')
        iso.add_fp(io.BytesIO(nd_encoded), len(nd_encoded),
                   '/openstack/latest/network_data.json;3',
                   rr_name='network_data.json',
                   joliet_path='/openstack/latest/network_data.json')
        iso.add_fp(io.BytesIO(nd_encoded), len(nd_encoded),
                   '/openstack/2017-02-22/network_data.json;4',
                   rr_name='network_data.json',
                   joliet_path='/openstack/2017-02-22/network_data.json')

        # empty vendor_data.json and vendor_data2.json
        vd = b'{}'
        iso.add_fp(io.BytesIO(vd), len(vd),
                   '/openstack/latest/vendor_data.json;5',
                   rr_name='vendor_data.json',
                   joliet_path='/openstack/latest/vendor_data.json')
        iso.add_fp(io.BytesIO(vd), len(vd),
                   '/openstack/2017-02-22/vendor_data.json;6',
                   rr_name='vendor_data.json',
                   joliet_path='/openstack/2017-02-22/vendor_data.json')
        iso.add_fp(io.BytesIO(vd), len(vd),
                   '/openstack/latest/vendor_data2.json;7',
                   rr_name='vendor_data2.json',
                   joliet_path='/openstack/latest/vendor_data2.json')
        iso.add_fp(io.BytesIO(vd), len(vd),
                   '/openstack/2017-02-22/vendor_data2.json;8',
                   rr_name='vendor_data2.json',
                   joliet_path='/openstack/2017-02-22/vendor_data2.json')

        # Dump to disk
        if os.path.exists(disk_path):
            os.unlink(disk_path)
        iso.write(disk_path)
        iso.close()

    def _allocate_vsock_cid(self, channel_name):
        # Hold a global cluster lock for the duration of the
        # check-then-act sequence. Without this, two concurrent
        # allocations (potentially on different nodes) could both
        # observe the same CID as unused via is_vsock_cid_in_use()
        # and then both write it via set_vsock_cid(), since the
        # set_vsock_cid lock is per-instance and so does not
        # serialise allocations across instances. The search is bounded
        # so that a database which cannot answer fails this allocation
        # instead of holding that lock for the length of the outage; see
        # VSOCK_CID_ALLOCATION_DRAWS.
        with locks.ClusterLock(
                'vsock_cids', None, 'global',
                op='Allocate vsock CID', timeout=30):
            deadline = time.time() + VSOCK_CID_ALLOCATION_TIMEOUT
            draws = 0
            for draws in range(1, VSOCK_CID_ALLOCATION_DRAWS + 1):
                cid = random.randint(3, 4294967295)
                if not mariadb.is_vsock_cid_in_use(cid):
                    self.set_vsock_cid(channel_name, cid)
                    return cid
                if time.time() > deadline:
                    break

            raise exceptions.VsockCIDAllocationFailed(
                f'Could not allocate a vsock CID for channel '
                f'{channel_name} after {draws} draws')

    def _create_domain_xml(self):
        """Create the domain XML for the instance."""

        os.makedirs(self.instance_path, exist_ok=True)
        with open(os.path.join(config.STORAGE_PATH, 'libvirt.tmpl')) as f:
            t = jinja2.Template(f.read())

        networks = []
        for ni in self.interfaces:
            n = network.Network.from_db(ni.network_uuid)
            networks.append(
                {
                    'macaddr': ni.macaddr,
                    'bridge': n.subst_dict()['vx_bridge'],
                    'model': _xml_attribute_escape(ni.model),
                    'mtu': config.MAX_HYPERVISOR_MTU - 50
                }
            )

        # The nvram_template variable is either None (use the installed OVMF
        # VARS image), or a UUID of a blob to fetch. The nvram template is only
        # used for UEFI boots.
        nvram_template_attribute = ''
        ovmf_code = ''
        if self.uefi:
            if not self.nvram_template:
                ovmf_code, ovmf_vars = select_ovmf_firmware(
                    self.secure_boot,
                    os.path.join(self.instance_path, 'nvram'))
                nvram_template_attribute = f"template='{ovmf_vars}'"
            else:
                # Fetch the nvram template
                b = blob.Blob.from_db(self.nvram_template)
                if not b:
                    raise exceptions.NVRAMTemplateMissing(
                        f'Blob {self.nvram_template} does not exist')
                b.ensure_local(instance_object=self)
                b.add_event(EVENT_TYPE_AUDIT, 'instance is using blob',
                            extra={'instance_uuid': self.uuid})
                shutil.copyfile(
                    blob.Blob.filepath(b.uuid), os.path.join(self.instance_path, 'nvram'))
                nvram_template_attribute = ''

                # The copied template's size decides which code image
                # can boot it.
                ovmf_code, _ = select_ovmf_firmware(
                    self.secure_boot,
                    os.path.join(self.instance_path, 'nvram'))

        # Convert side channels into extra devices. There are now several types
        # of side channel:
        #     * sf-agent side channels are implemented as virtio-serial domain
        #       sockets on the hypervisor, and serial posts on the guest.
        #     * sf-agent2 side channels are implemented as virtio-vsocks, with
        #       the guest being the server and the hypervisor being various
        #       client connections.
        #
        # The API layer has already checked that only valid side channels are
        # requested before we get here.
        extradevices = []
        side_channels = self.side_channels
        if side_channels:
            for channel in side_channels:
                if channel == 'sf-agent':
                    extradevices.append("<channel type='unix'>")
                    extradevices.append(
                        f"  <source mode='bind' path='{self.instance_path}/sc-{channel}'/>")
                    extradevices.append(
                        f'  <target type="virtio" name="{channel}" state="connected"/>')
                    extradevices.append("</channel>")
                elif channel == 'sf-agent2':
                    cid = self._allocate_vsock_cid(channel)
                    extradevices.append("<vsock model='virtio'>")
                    extradevices.append(f"    <cid auto='no' address='{cid}'/>")
                    extradevices.append('</vsock>')

        # NOTE(mikal): the database stores memory allocations in MB, but the
        # domain XML takes them in KB. That wouldn't be worth a comment here if
        # I hadn't spent _ages_ finding a bug related to it.
        # One row fetch for the two attributes, rather than one each
        # (issue #3695).
        with self.attribute_memo():
            block_devices = self.block_devices
            ports = self.ports
        vdi_type = self.video['vdi']

        x = t.render(
            uuid=self.uuid,
            memory=self.memory * 1024,
            vcpus=self.cpus,
            disks=block_devices.get('devices'),
            scsi_model=_get_scsi_controller_model(
                block_devices.get('devices'), self.uefi),
            networks=networks,
            instance_path=self.instance_path,
            console_port=ports.get('console_port'),
            vdi_port=ports.get('vdi_port'),
            vdi_tls_port=ports.get('vdi_tls_port'),
            video_model=_xml_attribute_escape(self.video['model']),
            video_memory=_xml_attribute_escape(self.video['memory']),
            uefi=self.uefi,
            secure_boot=self.secure_boot,
            nvram_template_attribute=nvram_template_attribute,
            ovmf_code=ovmf_code,
            extracommands=block_devices.get('extracommands', []),
            machine_type=self.machine_type,
            vdi_type=vdi_type,
            spice_concurrent=(vdi_type == 'spiceconcurrent'),
            spice_debug=(vdi_type == 'spicedebug'),
            extradevices=extradevices
        )

        # Libvirt re-writes the domain XML once loaded, so we store the XML
        # as generated as well so that we can debug. Note that this is _not_
        # the XML actually used by libvirt.
        self.add_event(
            EVENT_TYPE_MUTATE, 'libvirt domain XML',
            extra={
                'xml': x
            })

        # Validate domain XML syntax before passing to libvirt
        try:
            ET.fromstring(x)
        except ET.ParseError as e:
            self.enqueue_delete_due_error('invalid domain XML generated')
            raise exceptions.InvalidDomainXML(
                f'Generated domain XML is malformed: {e}')

        return x

    def is_powered_on(self) -> bool:
        with util_libvirt.LibvirtConnection() as lc:
            inst = lc.get_domain_from_sf_uuid(self.uuid)
            if not inst:
                # A missing domain is not powered on. This once returned the
                # string 'off', which is truthy, so create() marked instances
                # whose every power on attempt had failed as created and left
                # callers waiting for an agent that would never start (issue
                # 4280).
                return False

            return lc.extract_power_state(inst) == 'on'

    def power_on(self):
        # Generate a config drive. It is deliberate that this is in power_on now,
        # as a hard power off / on cycle should imply the re-creation of the
        # config drive. This is useful for hotplugged devices, because subsequent
        # cloud-init runs will now know about the new devices.
        if self.configdrive == 'openstack-disk':
            self._make_config_drive_openstack_disk(
                os.path.join(self.instance_path,
                             self.block_devices['devices'][1]['path']))

        # Create the actual instance. Sometimes on Ubuntu 20.04 we need to wait
        # for port binding to work. Revisiting this is tracked by issue 320 on
        # github. Additionally, sometimes ports are not released correctly by a
        # domain destroy, which means we need to reassign on domain start.
        self._power_on_last_error = None
        attempts = 1
        while not self._power_on_inner():
            if attempts >= POWER_ON_ATTEMPTS:
                self._record_power_state_after_failed_power_on()
                raise exceptions.InstancePowerOnFailed(
                    self._power_on_last_error)
            self.add_event(
                EVENT_TYPE_STATUS,
                'instance required an additional attempt to power on',
                extra={'attempt': attempts})
            time.sleep(1)
            attempts += 1

    def _record_power_state_after_failed_power_on(self):
        # Every attempt failed. Record what the domain really is, so that an
        # earlier 'on' is not left behind, along with the agent state that
        # power state demands: the guest never ran, and nothing else
        # corrects what the agent last said -- the monitor has no guest to
        # talk to, and the cleaner's inactive pass finds the power state
        # already written and does no more. So an instance which could not
        # start served agent state ready with power state off (issue 5351).
        #
        # If even the state cannot be read the outcome is unknowable, so
        # write nothing and leave the cleaner to settle it.
        with util_libvirt.LibvirtConnection() as lc:
            try:
                domain = lc.get_domain_from_sf_uuid(self.uuid)
                state = lc.extract_power_state(domain) if domain else 'off'
            except lc.libvirt.libvirtError as e:
                state = None
                self.add_event(
                    EVENT_TYPE_AUDIT,
                    'failed to determine instance power state after failed power on',
                    extra={'message': str(e)})

        if state:
            self.update_power_state(state)
            agent_state = AGENT_STATE_WHEN_NOT_RUNNING.get(state)
            if agent_state:
                self.agent_state = agent_state

    def _power_on_retry_prep(self, domain, message,
                             needs_port_reallocation=False):
        if needs_port_reallocation:
            message += ' (TCP ports reallocated)'
        self._power_on_last_error = message
        self.add_event(
            EVENT_TYPE_STATUS, 'instance power on requires new attempt',
            extra={'message': message})

        if needs_port_reallocation:
            self.deallocate_instance_ports()
            self.allocate_instance_ports()

        # We need to delete the nvram file before we can undefine
        # the domain. This will be recreated by libvirt on the next
        # attempt.
        nvram_path = os.path.join(self.instance_path, 'nvram')
        if os.path.exists(nvram_path):
            os.unlink(nvram_path)

        if domain:
            domain.undefine()

    def _power_on_inner(self):
        with util_libvirt.LibvirtConnection() as lc:
            try:
                domain = lc.get_domain_from_sf_uuid(self.uuid)
                if not domain:
                    domain_xml = self._create_domain_xml()
                    domain = lc.define_xml(domain_xml)
                    if not domain:
                        self.enqueue_delete_due_error(
                            'power on failed to create domain')
                        raise exceptions.NoDomainException()
            except lc.libvirt.libvirtError as e:
                if str(e).find("Invalid value for attribute 'port' in element "
                               "'graphics'") != -1:
                    self._power_on_retry_prep(
                        None, str(e), needs_port_reallocation=True)
                    return False
                else:
                    self._power_on_retry_prep(
                        None, f'unhandled instance definition error: {str(e)}',
                        needs_port_reallocation=True)
                    return False

            # Both taken on this node's clock and recorded on the poweron
            # event below. sf-resources stamps each metrics publish with when
            # it enumerated domains, on the same clock. create() returns once
            # the domain is active, so an enumeration which started at or
            # after libvirt_returned_at has certainly counted this domain,
            # and one which started before libvirt_requested_at certainly has
            # not; between the two, create() was still running and either is
            # possible. That is how a reader attributes a node's measurement
            # to this instance when other instances are starting and stopping
            # on the node too.
            libvirt_requested_at = time.time()
            started = False
            try:
                domain.create()
                libvirt_returned_at = time.time()
                started = True
            except lc.libvirt.libvirtError as e:
                if util_libvirt.is_domain_already_running(e):
                    # A paused domain is active too, so it lands here.
                    # Powering it on would leave it paused while answering
                    # success; unpause is the operation which resumes it. A
                    # running domain is a success, and falls through so its
                    # autostart flag and power state are set as for a fresh
                    # start. That is also how a running instance whose
                    # autostart flag was lost gets it back.
                    if lc.extract_power_state(domain) == 'paused':
                        raise exceptions.InvalidLifecycleState(
                            'you cannot power on a paused instance; '
                            'unpause it instead') from e
                elif (str(e).find('Failed to find an available port: '
                                  'Address already in use') != -1):
                    self._power_on_retry_prep(
                        domain, str(e), needs_port_reallocation=True)
                    return False
                elif str(e).find('reds_init_socket: binding socket') != -1:
                    self._power_on_retry_prep(
                        domain, str(e), needs_port_reallocation=True)
                    return False
                elif (str(e).find('internal error: process exited while '
                                  'connecting to monitor') != -1):
                    self._power_on_retry_prep(
                        domain, str(e), needs_port_reallocation=False)
                    return False
                else:
                    # Undefine the domain, so the retry defines fresh XML
                    # naming the reallocated ports rather than starting the
                    # old domain again.
                    self._power_on_retry_prep(
                        domain, f'unhandled instance start error: {str(e)}',
                        needs_port_reallocation=True)
                    return False

            try:
                domain.setAutostart(1)
            except lc.libvirt.libvirtError as e:
                self.add_event(
                    EVENT_TYPE_AUDIT, 'instance autostart configuration error',
                    extra={'message': str(e)})
                raise e

            try:
                self.update_power_state(lc.extract_power_state(domain))
            except lc.libvirt.libvirtError as e:
                self.add_event(
                    EVENT_TYPE_AUDIT,
                    'failed to determine instance power state during initial power on',
                    extra={'message': str(e)})
                raise e

            if not started:
                # This call did not start the domain, so it has no timing
                # to bracket, and the agent has not restarted: sidechannel
                # only writes agent_state when its cached view changes, so
                # resetting it here would leave it reading "no contact".
                self.add_event(EVENT_TYPE_AUDIT, 'poweron')
                return True

            # The domain has just started, so whatever the agent said
            # before no longer holds. A monitor which handshook with the
            # new guest between create() and this write cached "ready" and
            # will not write it again, so have it restarted to correct the
            # "no contact" written here.
            self.agent_state = constants.AGENT_NEVER_TALKED
            self._restart_sidechannel_monitor('from power on')
            self.add_event(
                EVENT_TYPE_AUDIT, 'poweron',
                extra={'libvirt_requested_at': libvirt_requested_at,
                       'libvirt_returned_at': libvirt_returned_at})
            return True

    def power_off(self):
        with util_libvirt.LibvirtConnection() as lc:
            inst = lc.get_domain_from_sf_uuid(self.uuid)
            if not inst:
                return

            # The same node-clock anchors power_on() records, with the same
            # meaning: destroy() returns once the domain is inactive. The
            # event's own timestamp is no substitute, because it is only
            # written after two attribute writes and so can post-date the
            # first enumeration which no longer saw this domain. They are
            # recorded only when this call is the one which stopped the
            # domain -- deleting an instance calls power_off() more than
            # once, and a destroy() which found the domain already stopped,
            # or failed, says nothing about when it went away.
            extra = None
            libvirt_requested_at = time.time()
            try:
                inst.destroy()
                extra = {
                    'libvirt_requested_at': libvirt_requested_at,
                    'libvirt_returned_at': time.time()
                }
            except lc.libvirt.libvirtError as e:
                if not util_libvirt.is_domain_not_running(e):
                    self.log.error('Failed to delete domain: %s', e)
                    self._check_domain_stopped_after_failed_destroy(lc, inst, e)

            # Autostart is the only thing which restarts this domain after a
            # hypervisor reboot, so clear it to keep a powered off instance
            # off. A failure is recorded rather than raised: the domain is
            # off either way, and the cleaner retries the clear.
            #
            # Only a domain which did stop reaches here. If destroy() failed
            # and the domain is still running, it must keep the flag, because
            # nothing ever sets it again on a running domain:
            # _check_domain_stopped_after_failed_destroy() raises in that case
            # rather than letting it be recorded as off.
            try:
                inst.setAutostart(0)
            except lc.libvirt.libvirtError as e:
                self.add_event(
                    EVENT_TYPE_AUDIT, 'instance autostart configuration error',
                    extra={'message': str(e)})

            # power_state first, then agent_state. That order is what lets
            # the sidechannel monitor reconcile its own writes against
            # power_state without a lock -- see
            # record_observed_agent_state(). pause(), power_on() and the
            # cleaner's detected power off all write in this order too.
            self.update_power_state('off')
            self.agent_state = constants.AGENT_INSTANCE_OFF
            self.add_event(EVENT_TYPE_AUDIT, 'poweroff', extra=extra)

    def _check_domain_stopped_after_failed_destroy(self, lc, domain, error):
        # destroy() can fail after the domain has stopped, so ask libvirt
        # whether it is still running before deciding what to record.
        # Returns if the domain did stop. Otherwise raises, leaving autostart
        # and agent_state alone, because the instance is not off.
        try:
            still_active = domain.isActive()
            if still_active:
                power_state = lc.extract_power_state(domain)
        except lc.libvirt.libvirtError as e:
            # The outcome is unknowable, so write no power state and leave
            # the cleaner to settle it.
            self.add_event(
                EVENT_TYPE_AUDIT,
                'failed to determine instance power state after failed power off',
                extra={'message': str(e)})
            raise exceptions.InstancePowerOffFailed(str(error)) from error

        if not still_active:
            return

        self.update_power_state(power_state)
        self.add_event(
            EVENT_TYPE_AUDIT, 'poweroff failed', extra={'message': str(error)})
        raise exceptions.InstancePowerOffFailed(str(error)) from error

    def reboot(self, hard=False):
        with util_libvirt.LibvirtConnection() as lc:
            inst = self._active_domain_or_refuse(lc, 'reboot')

            try:
                if not hard:
                    inst.reboot(flags=lc.libvirt.VIR_DOMAIN_REBOOT_ACPI_POWER_BTN)
                    self.add_event(EVENT_TYPE_AUDIT, 'soft reboot')
                else:
                    inst.reset()
                    self.add_event(EVENT_TYPE_AUDIT, 'hard reboot')
            except lc.libvirt.libvirtError as e:
                # The domain can shut off between the active domain guard
                # above and the reboot attempt.
                if util_libvirt.is_domain_not_running(e):
                    raise exceptions.InvalidLifecycleState(
                        'you cannot reboot a powered off instance') from e
                raise

    def _active_domain_or_refuse(self, lc, operation):
        """This instance's active libvirt domain, or refuse the operation.

        Our domains are persistent, so a powered off instance is normally a
        defined but inactive domain. No domain at all is also possible if the
        instance has never been started on this node. Either way it doesn't
        make sense to reboot, pause or unpause a powered off machine.
        """
        domain = lc.get_domain_from_sf_uuid(self.uuid)
        if not domain or not domain.isActive():
            raise exceptions.InvalidLifecycleState(
                f'you cannot {operation} a powered off instance')
        return domain

    def _drive_domain_to(self, lc, domain, libvirt_call, target, operation,
                         already_there=None):
        """Ask libvirt for a power state until the domain reports it.

        Returns the number of attempts made, which is zero when the domain
        was already in the target state. Callers which must tell "this call
        changed the guest" from "it was already so" read that: the domain
        already being there is a success which asked libvirt for nothing,
        and is also how the cleaner having written the value first is not
        read as "the operation did not take effect".

        suspend() and resume() return before the domain has reached the new
        state, and the state read before a call is the old one, so success
        is the domain's own state rather than the call returning. Three
        attempts, a second apart, then give up.

        already_there, where given, recognises libvirt refusing the call
        because the domain is in the target state already. That is the state
        the caller wanted, so raising would answer an error for a change
        which happened: the state read before the call can race one which
        landed after it, from an earlier attempt or from another caller. The
        next state read sees it.
        """
        attempts = 0
        while lc.extract_power_state(domain) != target:
            if attempts > 2:
                self.add_event(EVENT_TYPE_AUDIT, f'{operation} failed')
                raise exceptions.InvalidLifecycleState(
                    f'{operation} failed after {attempts} attempts')

            if attempts:
                time.sleep(1)
            attempts += 1

            try:
                libvirt_call()
            except lc.libvirt.libvirtError as e:
                # The domain can shut off between the active domain guard in
                # the caller and this call.
                if util_libvirt.is_domain_not_running(e):
                    raise exceptions.InvalidLifecycleState(
                        f'you cannot {operation} a powered off instance') from e
                if already_there and already_there(e):
                    continue
                raise

            self.add_event(
                EVENT_TYPE_AUDIT, operation, extra={'attempt': attempts})

        return attempts

    def pause(self):
        with util_libvirt.LibvirtConnection() as lc:
            inst = self._active_domain_or_refuse(lc, 'pause')
            self._drive_domain_to(lc, inst, inst.suspend, 'paused', 'pause')

            # power_state first, then agent_state -- see power_off().
            self.update_power_state('paused')
            self.agent_state = constants.AGENT_INSTANCE_PAUSED

    def unpause(self):
        with util_libvirt.LibvirtConnection() as lc:
            inst = self._active_domain_or_refuse(lc, 'unpause')
            attempts = self._drive_domain_to(
                lc, inst, inst.resume, 'on', 'unpause',
                already_there=util_libvirt.is_domain_already_running)

            self.update_power_state('on')
            if not attempts:
                # The domain was already running, so this call thawed
                # nothing. agent_state is left alone: sidechannel only
                # rewrites it when its own cached view changes, so resetting
                # it to AGENT_NEVER_TALKED on an instance which is already
                # running would strand a connected agent at "not ready (no
                # contact)".
                return

            self.agent_state = constants.AGENT_NEVER_TALKED
            self._restart_sidechannel_monitor('from unpause')

    def _restart_sidechannel_monitor(self, source):
        # A write of AGENT_NEVER_TALKED, by unpause() or a power on which
        # started the domain, is only corrected by the sidechannel monitor
        # when the monitor's own cached view of the agent changes, which a
        # short pause or a monitor which handshook too early leaves
        # unchanged -- the stale cache is described in full beside
        # AGENT_REPLY_GAP in daemons/sidechannel/main.py. Setting the
        # monitor's abort file has the daemon replace it whatever the
        # timing: the monitor exits, is reaped, and its replacement
        # re-handshakes with the agent and writes what it finds.
        #
        # Only the monitor's file is set. An in-flight agent operation
        # has an executor with an abort file of its own and is left
        # alone -- the guest was frozen under it, and its budgets decide
        # what that means, as they do for any other stall.
        #
        # This runs on the hypervisor, which is the only place the file
        # means anything. Without /run/sf there is no sidechannel daemon
        # to tell, and a failure to write is not a failure to unpause or
        # power on: the guest is running, and the monitor's reply gap
        # check is a backstop for a pause long enough to show as a gap in
        # replies.
        abort_path = daemon.sidechannel_abort_path(self.uuid)
        if not os.path.isdir(os.path.dirname(abort_path)):
            return
        try:
            daemon.set_abort_path(abort_path, source)
        except OSError as e:
            LOG.with_fields({
                'instance': self.uuid,
                'abort_path': abort_path,
                'error': str(e)
            }).warning('Failed to request a sidechannel monitor restart')

    def get_console_data(self, length):
        console_path = os.path.join(self.instance_path, 'console.log')
        if not os.path.exists(console_path):
            return ''

        d = None
        file_length = os.stat(console_path).st_size
        with open(console_path, 'rb') as f:
            if length != -1:
                offset = max(0, file_length - length)
                f.seek(offset)
            d = f.read()
        return d

    def delete_console_data(self):
        console_path = os.path.join(self.instance_path, 'console.log')
        if not os.path.exists(console_path):
            return
        os.truncate(console_path, 0)
        self.add_event(EVENT_TYPE_AUDIT, 'console log cleared')

    def enqueue_delete(self):
        """Cancel what targets this instance, then enqueue its delete.

        Raises DatabaseUnavailable, and enqueues nothing, when the
        outstanding operations cannot be read. The walk below exists to
        abort them and to make the delete wait for a snapshot or an
        earlier delete; an empty answer from a failed read would abort
        nothing and wait for nothing, and the delete would race the
        snapshot's disks. There is no best-effort form: a delete is
        never enqueued blind.

        Who retries is the caller's business. The API answers 503 and
        the client retries. enqueue_delete_due_error() catches the
        exception and leaves the instance errored, to be deleted
        explicitly. The cleaner's re-enqueue of a delete-wait instance
        lets it propagate: a database outage is a per-domain error
        there, and a later pass tries again.
        """
        # If this instance is not on a node, just enqueue on this node
        placement = self.placement
        if not placement.get('node'):
            node = config.NODE_UUID
        else:
            node = placement['node']

        if not node:
            self.add_event(
                EVENT_TYPE_AUDIT,
                'cannot enqueue delete, instance has no placement '
                'and local node UUID is not configured')
            return

        # Cancel every outstanding operation which targets this instance,
        # observational sweeps included, so that none of them runs against
        # an instance being deleted. Snapshots are protected, because their
        # artifact outlives the instance, and the delete waits for them
        # instead. So is an outstanding delete, because it is already doing
        # the work this request is asking for: aborting it stopped nothing
        # (the abort is only read between tasks) and left its own completion
        # write to be refused, since abort has no transition to complete
        # (issue 4722). The delete enqueued below waits for it and finds
        # the instance gone, or finishes the job if it did not. The newest
        # mutating operation is waited for too, re-read here in case one was
        # enqueued after the walk. Operations which only target other
        # objects, such as the network reconcile work an instance's start or
        # hot-plug depends on, are left alone: other instances share them.
        #
        # An image fetch is left alone as well, for the reason a snapshot
        # is: the blob it is moving is cluster wide, is most of the cost
        # already paid, and outlives the instance which asked for it.
        # Aborting it stopped nothing either -- the abort is only read
        # between tasks -- but it did make the operation terminal, so the
        # deleted-object sweep hard deleted it CLUSTER_OPERATION_RETENTION
        # seconds later with the transfer still moving bytes, and the
        # completion write at the end of that transfer had no state row
        # left to write to (issue 5253). Unlike a snapshot it is not
        # waited for, because it touches none of this instance's disks: a
        # delete which overtakes it is correct, and waiting would hold the
        # instance's placement for the length of a download.
        survivors = []
        unwaited = set()
        for t in self.get_cluster_operations(outstanding_only=True,
                                             raise_on_error=True):
            op = t.op
            if (niso_tasks.instance_snapshot in op.tasks
                    or nio_tasks.instance_delete in op.tasks):
                survivors.append(op)
                continue

            if afo_tasks.image_fetch in op.tasks:
                add_event_multi(
                    EVENT_TYPE_AUDIT, [self, op],
                    'image fetch left running by enqueued delete request')
                unwaited.add(str(op.uuid))
                continue

            add_event_multi(
                EVENT_TYPE_AUDIT, [self, op],
                'task aborted due to enqueued delete request')
            try:
                op.state = bco.STATE_ABORT
            except exceptions.InvalidStateException:
                # The operation has already reached a terminal state.
                op.add_event(EVENT_TYPE_AUDIT, 'failed to abort operation')

        runs_after = [
            {'op_type': op.object_type, 'op_uuid': str(op.uuid)}
            for op in survivors
        ]
        # The newest mutating operation is often a snapshot already listed
        # above, and the delete would otherwise check it twice per deferral.
        # Read strictly for the same reason as the walk: a None from a
        # failed read would wait for nothing.
        pointer = self.latest_cluster_operation(raise_on_error=True)
        if pointer is not None and str(pointer['op_uuid']) in unwaited:
            # An image fetch the walk above deliberately did not wait for.
            # Waiting for it here, because it happens to be the newest
            # mutating operation, would undo that decision.
            pointer = None
        if pointer is None or str(pointer['op_uuid']) not in {
                r['op_uuid'] for r in runs_after}:
            runs_after.append(pointer)

        nio_create_and_enqueue(
            node,
            self.uuid,
            [nio_tasks.instance_delete],
            PRIORITY.user_facing,
            runs_after=runs_after,
            request_id=util_general.get_request_id())

    def enqueue_delete_due_error(self, error_msg, stage=None):
        # Error needs to be set immediately so that API clients get
        # correct information. The VM and network tear down can be delayed.
        #
        # ``stage`` is the scheduling stage which refused the instance,
        # for the callers which have one. It is recorded beside the
        # message so a client can tell a transient capacity refusal from
        # a permanent one without matching on the prose (issue 4568); a
        # caller with no stage passes none, which clears any stage an
        # earlier refusal left behind.
        if self.state.value == self.STATE_DELETED:
            return

        # enter_error_state() writes the message with the state. Setting
        # self.error again afterwards would only overwrite the reason it
        # recorded -- with an empty one, for a caller which had none.
        try:
            self.enter_error_state(f'{self.state.value}-error', error_msg)
        except Exception:
            # We can land here if there is a serious database error.
            self.enter_error_state(self.STATE_ERROR, error_msg)

        log = LOG.with_fields({'instance_uuid': self.uuid})
        try:
            self._record_refusal_stage(stage)
        except Exception as e:
            # The stage which produced the error is an annotation; failing
            # to record it must not prevent the instance being cleaned up
            # (issue 4112).
            log.error(
                f'Failed to record refusal stage before delete: {e}')

        try:
            self.enqueue_delete()
        except exceptions.DatabaseUnavailable as e:
            # The instance is already errored, which is what its client
            # waits on. A delete enqueued without reading the operations
            # targeting the instance would abort nothing and wait for no
            # snapshot, so none is enqueued: the instance stays errored,
            # holding its placement, until it is deleted explicitly. That
            # is the same outcome as a start which errors an instance and
            # then fails to queue its delete (see
            # NodeInstNetdescOp._dependency_failed), and nothing retries
            # either. This is an error handler, so the exception must not
            # escape: the API paths which call it are reporting a
            # scheduling failure, not an outage, and an operation's
            # handler must finish marking the operation.
            log.error(
                f'Could not enqueue delete of errored instance: {e}')
            self.add_event(
                EVENT_TYPE_AUDIT,
                'delete not enqueued after error, outstanding operations '
                'unreadable; delete the instance to clean it up',
                extra={'error': str(e)}, log_as_error=True)

    def snapshot(self, all=False, device=None, max_versions=None, thin=False):
        disks = self.block_devices['devices']

        # Include NVRAM as a snapshot option if we are UEFI booted
        if self.uefi:
            disks.append({
                'type': 'nvram',
                'device': 'nvram',
                'path': os.path.join(self.instance_path, 'nvram'),
                'snapshot_ignores': False
            })

        # Filter if requested
        if device:
            new_disks = []
            for d in disks:
                if d['device'] == device:
                    new_disks.append(d)
            disks = new_disks
        elif not all:
            disks = [disks[0]]
        self.log.with_fields({'devices': disks}).info('Devices for snapshot')

        out = {}
        snapshots = []
        for disk in disks:
            if disk['snapshot_ignores']:
                continue

            if disk['type'] not in ['qcow2', 'nvram']:
                continue

            if not os.path.exists(disk['path']):
                continue

            # By ownership, because this ends in add_index -- here for
            # nvram, and in node_inst_snap_op for everything else --
            # and add_index ends in delete_old_versions. The target
            # namespace is fixed as the instance's own, so there are no
            # two cases to authorise apart and the create comes free.
            #
            # Not currently reachable as a cross namespace write: the
            # URL contains the instance UUID and type_filter pins it to
            # TYPE_SNAPSHOT, so nothing else resolves here. That is an
            # argument for the guard being cheap rather than for going
            # without it -- the next artifact type minted against an
            # instance URL should not have to rediscover the rule.
            a = artifact.Artifact.owned_from_url_or_new(
                artifact.Artifact.TYPE_SNAPSHOT,
                f'{artifact.INSTANCE_URL}{self.uuid}/{disk["device"]}',
                name=f'{self.uuid}/{disk["device"]}',
                max_versions=max_versions, namespace=self.namespace)

            blob_uuid = str(uuid4())
            out[disk['device']] = {
                'source_url': a.source_url,
                'artifact_uuid': str(a.uuid),
                'blob_uuid': blob_uuid
            }

            if disk['type'] == 'nvram':
                # These are small and don't use qemu-img to capture, so just
                # do them now.
                dest_path = blob.Blob.ensure_filepath(blob_uuid)
                shutil.copyfile(disk['path'], dest_path)

                st = os.stat(dest_path)
                b = blob.Blob.new(blob_uuid, time.time(), time.time())
                b.size = st.st_size
                b.observe()
                b.verify_checksum()

                a.add_index(blob_uuid, force=True)
                a.state = artifact.Artifact.STATE_CREATED

            else:
                snapshots.append(niso_snapshot(
                    disk=disk,
                    artifact_uuid=a.uuid,
                    blob_uuid=blob_uuid,
                    thin=thin
                ))

        # Every outstanding mutating operation on this instance, not just
        # the newest: a snapshot reads the disks a start, a hot plug, a
        # delete or another snapshot is changing, and the newest operation
        # is only a sufficient wait when it was itself chained behind the
        # older ones (issue 4673).
        niso_create_and_enqueue(
            config.NODE_UUID,
            self.uuid,
            snapshots,
            [niso_tasks.instance_snapshot],
            PRIORITY.user_facing_high_io,
            runs_after=self.pending_cluster_operation_dependencies(),
            request_id=util_general.get_request_id())

        self.add_event(EVENT_TYPE_AUDIT, 'snapshot requested', extra=out)
        return out

    def archive_console_log(self):
        console_path = os.path.join(self.instance_path, 'console.log')
        if not os.path.exists(console_path):
            return

        st = os.stat(console_path)
        if st.st_size > 0:
            # These two artifacts need to appear in this order, or the system
            # artifact wont be created because system can "see" the other
            # namespace.
            artifacts = []
            if self.namespace != 'system':
                artifacts.append(artifact.Artifact.new(
                    artifact.Artifact.TYPE_OTHER,
                    f'{artifact.INSTANCE_URL}{self.uuid}/console',
                    name=f'{self.uuid}/console', max_versions=1,
                    namespace='system'))
            artifacts.append(artifact.Artifact.new(
                    artifact.Artifact.TYPE_OTHER,
                    f'{artifact.INSTANCE_URL}{self.uuid}/console',
                    name=f'{self.uuid}/console', max_versions=1,
                    namespace=self.namespace))

            blob_uuid = str(uuid4())
            dest_path = blob.Blob.ensure_filepath(blob_uuid)
            shutil.copyfile(console_path, dest_path)

            b = blob.Blob.new(blob_uuid, time.time(), time.time())
            b.size = st.st_size
            b.set_lifetime(config.ARCHIVE_INSTANCE_CONSOLE_DURATION * 3600 * 24)
            b.observe()
            b.verify_checksum()

            for a in artifacts:
                a.add_index(blob_uuid)
                a.state = artifact.Artifact.STATE_CREATED
                self.add_event(
                    EVENT_TYPE_AUDIT, 'the console log for this instance was archived',
                    extra={
                        'namespace': a.namespace,
                        'artifact': a.uuid,
                        'blob': b.uuid
                        })
        else:
            self.add_event(
                EVENT_TYPE_AUDIT,
                'the console log for this instance was not archived as it was empty')

    @property
    def agent_operations(self):
        return self._db_get_attribute('agent_operations')

    def agent_operations_queued(self):
        """The uuids on this instance's agent operation dispatch queue, in order.

        The attribute holds two lists, written by
        agent_operation_enqueue(): "queue" is the dispatch queue, whose
        entries are retired lazily by agent_operation_next() once their
        operation reaches a terminal state -- so it can still hold
        operations which have finished -- and "all" is the permanent log
        of every operation the instance has ever had. Every reader which only wants to look at
        the queue comes through here, so that which key that is lives in
        one place -- the external view asked for a key nobody writes
        ("queued") and so silently reported an empty queue for every
        instance until issue #4826. agent_operation_next() is the
        exception and reads the attribute itself, because it rewrites
        the queue under the attribute's lock.
        """
        return self.agent_operations.get('queue', [])

    def agent_operation_next(self):
        """Return the next dispatchable agent operation, leaving it queued.

        The queue entry is the unit of durability: an operation stays at
        the head of the queue until it reaches a terminal state, at which
        point a later call lazily pops it. This makes dispatch crash safe
        -- if the sidechannel daemon or its executor thread dies anywhere
        between selecting an operation and the operation finishing, the
        entry is still at the head for something to act on, instead of
        the operation being orphaned mid-flight with no queue entry (the
        failure mode this replaces, which presented as an agent operation
        stuck in the queued state while the instance's agent was ready).

        An EXECUTING head is therefore left where it is rather than
        returned or retired: something is working on it, and the entry is
        what remains if that something dies. Nothing in this method can
        tell a live executor from a dead one, so an EXECUTING head with
        no executor behind it would sit here forever; resolving that is
        the node-local reaper's job (Monitor.reap_instance_executors in
        the sidechannel daemon), and that reaper is what turns this
        stricter durability rule back into a queue which drains.

        The caller must ensure only one executor runs per instance at a
        time -- instances are placed on exactly one hypervisor and the
        sidechannel daemon there skips instances with a live executor, so
        the operation being visible at the head during execution cannot
        double dispatch.

        This is also the first of the deadline enforcement points. A
        queued head whose wall-clock deadline has passed is expired and
        retired here, and the next entry considered in the same pass,
        so work the caller has already abandoned never occupies the
        executor. Heads in the initial or preflight states are left
        alone: they are mid-creation, and their enforcement point is
        NodeAgentopOp._preflight(). One whose preflight never runs is
        expired by the node-local reaper instead, and then retired
        here like any other terminal head.
        """
        # First check cheaply if there are any agent operations queued. This is
        # likely to be the case 99% of the time.
        if not self._db_get_attribute('agent_operations', {}).get('queue', []):
            return None

        # Now do it safely with the lock held
        with self.get_lock_attr('agent_operations', 'Next agent operation'):
            db_data = self._db_get_attribute('agent_operations')
            queue = db_data.get('queue', [])

            changed = False
            result = None
            while queue:
                agentop = AgentOperation.from_db(queue[0])
                if not agentop:
                    # AgentOp is invalid, remove from queue and consider the
                    # next entry.
                    queue.pop(0)
                    changed = True
                    continue

                # Read once and passed down. deadline_passed() would
                # otherwise resolve a NULL deadline's anchor with a
                # second uncached GetState, on a path polled per ready
                # instance every five seconds.
                state = agentop.state
                if state.value == AgentOperation.STATE_QUEUED:
                    if agentop.deadline_passed(state=state):
                        # The caller's wall-clock budget ran out while
                        # this sat in the queue. Retire it here rather
                        # than letting it occupy the instance's single
                        # executor slot doing work nobody is waiting
                        # for any more, and consider the next entry in
                        # the same pass.
                        agentop.expire(
                            'the operation deadline passed while queued',
                            AgentOperation.EXPIRY_REASON_DEADLINE)
                        queue.pop(0)
                        changed = True
                        continue

                    # Dispatchable. Leave it on the queue -- it is retired
                    # by a later call once it has left the QUEUED state.
                    result = agentop
                    break

                if state.value in (dbo.STATE_INITIAL,
                                   AgentOperation.STATE_PREFLIGHT):
                    # Not yet dispatchable (the API is mid-enqueue, or a
                    # preflight task has yet to promote it). We like
                    # maintaining order, so claim we have no work to do
                    # right now.
                    #
                    # Deliberately not deadline checked, even though the
                    # deadline may well have passed: expiring a head
                    # whose preflight task is running would race that
                    # task, and preflight enforces the deadline itself
                    # (NodeAgentopOp._preflight). A preflight task which
                    # never runs at all -- its cluster operation was
                    # lost, or the API server died mid-enqueue -- is
                    # instead caught by the node-local reaper, which
                    # waits out a grace period past the deadline so as
                    # not to race a live task, and expires the head (see
                    # expire_unpromoted_head() in the sidechannel
                    # daemon, and issue #4539). The next call here then
                    # retires it.
                    break

                if state.value == AgentOperation.STATE_EXECUTING:
                    # Being worked on. The entry stays at the head until
                    # the operation is terminal, so that an executor
                    # which dies mid-flight leaves something behind for
                    # the sidechannel daemon's reaper to find. Nothing
                    # is dispatchable meanwhile: the instance already
                    # has an executor, so the dispatcher skips it.
                    break

                if state.value in AgentOperation.TERMINAL_STATES:
                    # COMPLETE, ERROR, EXPIRED, ABORT or DELETED: this
                    # operation is finished with the queue. Retire the
                    # entry and consider the next one. This also
                    # unwedges a queue whose head errored, expired,
                    # aborted or was deleted, which previously blocked
                    # the instance's queue forever.
                    queue.pop(0)
                    changed = True
                    continue

                # A state this method has not been taught about, which
                # can only arrive by adding one to AgentOperation without
                # classifying it here. Treat it as not dispatchable and
                # preserve order rather than guessing: retiring an entry
                # for an operation which might still be live is the one
                # outcome this queue cannot recover from. Also stops the
                # loop, which would otherwise spin forever having neither
                # popped nor broken.
                self.log.with_fields({
                    'agentoperation': agentop.uuid,
                    'state': state.value
                }).error('Agent operation queue head is in an unknown state')
                break

            if changed:
                db_data['queue'] = queue
                self._db_set_attribute('agent_operations', db_data)
            return result

    def agent_operation_enqueue(self, agentop_uuid):
        with self.get_lock_attr('agent_operations', 'Enqueue agent operation'):
            # NOTE(mikal): the "queue" entry is agent operations not yet executed,
            # the "all" entry is a log of all agent operations ever. We need "all",
            # otherwise its quite hard to lookup an executed agent operation if
            # you've lost its UUID.
            db_data = self._db_get_attribute('agent_operations')
            if 'queue' not in db_data:
                db_data['queue'] = []
            if 'all' not in db_data:
                db_data['all'] = []

            # Ensure UUID is stored as a string for JSON serialization
            agentop_uuid_str = str(agentop_uuid)
            db_data['queue'].append(agentop_uuid_str)
            db_data['all'].append(agentop_uuid_str)
            self._db_set_attribute('agent_operations', db_data)

    def get_screenshot(self):
        blob_uuid = str(uuid4())
        dest_path = blob.Blob.ensure_filepath(blob_uuid)

        with util_libvirt.LibvirtConnection() as lc:
            lc.get_screenshot(self.uuid, dest_path + '.partial')

        b = blob.Blob.new(blob_uuid, time.time(), time.time())
        b.register()

        self.add_event(EVENT_TYPE_AUDIT, 'acquired screenshot of instance console',
                       extra={'blob': blob_uuid})

        return blob_uuid

    def send_console_keys(self, chords, hold_ms):
        with util_libvirt.LibvirtConnection() as lc:
            try:
                lc.send_keys(self.uuid, chords, hold_ms)
            except exceptions.NoDomainException:
                raise exceptions.InvalidLifecycleState(
                    'instance is not running, cannot send console keystrokes')

        # The keystrokes themselves are deliberately not recorded: a
        # first boot wizard asks for passwords, and an event is a durable,
        # queryable record on the instance.
        self.add_event(EVENT_TYPE_AUDIT, 'sent keystrokes to instance console',
                       extra={'chords': len(chords), 'hold_ms': hold_ms})

    def hot_plug_interface(self, n, ni):
        # Attach the interface device via libvirt. The network reconcile
        # (create-on-hypervisor + ensure_mesh) and the wait for it are the
        # caller's responsibility -- node_inst_net_iface_op does the
        # reconcile and defers this attach on the mesh op rather than
        # blocking a worker on raise_for_error().
        with util_libvirt.LibvirtConnection() as lc:
            inst = lc.get_domain_from_sf_uuid(self.uuid)
            if not inst or not inst.isActive():
                raise exceptions.InvalidLifecycleState(
                    'instance is not running, cannot hot plug interface')

            bridge = n.subst_dict()['vx_bridge']
            mtu = config.MAX_HYPERVISOR_MTU - 50
            model = _xml_attribute_escape(ni.model)
            device_xml = f'''    <interface type="bridge">
      <mac address="{ni.macaddr}"/>
      <source bridge="{bridge}"/>
      <model type="{model}"/>
      <mtu size="{mtu}"/>
      </interface>
      '''

            flags = (lc.libvirt.VIR_DOMAIN_AFFECT_CONFIG |
                     lc.libvirt.VIR_DOMAIN_AFFECT_LIVE)
            try:
                inst.attachDeviceFlags(device_xml, flags=flags)
            except lc.libvirt.libvirtError as e:
                add_event_multi(
                    EVENT_TYPE_AUDIT, [self, n, ni],
                    'hot plug interface failed',
                    extra={'error': str(e)})
                raise exceptions.InvalidLifecycleState(
                    f'hot plug interface failed: {e}')

            add_event_multi(
                EVENT_TYPE_AUDIT, [self, n, ni], 'hot plugged interface')
            self._record_domain_xml()

    def socket_on_vsock_channel(self, channel, port=1025):
        cid = self.vsock_cid(channel)
        if not cid:
            raise exceptions.NoSuchChannel(f'No such channel {channel}')

        return ConnectedVSockChannel(channel, cid, port, self.log)


class Instances(dbo_iter):
    base_object = Instance

    def _resolve_prefilter_to_states(self):
        # Instances deliberately differs from the base class: when no
        # prefilter is set, do not filter on state (return every
        # instance and let predicate filters scope). The base class
        # default of ACTIVE_STATES is kept for other inheritors.
        #
        # 'undeleted' is instance-only as well, because only instances
        # have a state which is neither active nor finished with
        # (delete-wait-error).
        if self.prefilter == 'undeleted':
            return set(Instance.UNDELETED_STATES)
        if self.prefilter is None:
            return set()
        return super()._resolve_prefilter_to_states()

    def _find(self, criteria):
        return mariadb.find_instances(criteria)

    def _to_static_values(self, data):
        return Instance._static_values_to_dict(data)

    def __iter__(self):
        for _, static_values in self.get_iterator():
            inst = Instance(static_values)
            if not inst:
                continue
            filtered = self.apply_filters(inst)
            if filtered:
                yield filtered


def placement_filter(node, inst):
    p = inst.placement
    return p.get('node') == node


def this_node_filter(inst):
    return placement_filter(config.NODE_UUID, inst)


# Convenience helpers
def healthy_instances_on_node(n):
    return Instances(
        [partial(placement_filter, str(n.uuid))],
        prefilter='healthy')


def undeleted_instances_on_node(n):
    """Every instance on node n which has not reached deleted.

    The deleted-node cleanup needs this rather than
    healthy_instances_on_node(): an instance whose node failed is often
    in an error state or stuck in delete-wait, and once the node is gone
    nothing else will ever move it on (issue 4868).
    """
    return Instances(
        [partial(placement_filter, str(n.uuid))],
        prefilter='undeleted')


def instances_in_namespace(namespace):
    return Instances(namespace=namespace)


def all_instances():
    for object_uuid in mariadb.get_all_instance_uuids():
        i = Instance.from_db(object_uuid, suppress_failure_audit=True)
        if i:
            yield i


def _blob_dependency_chain(
        blob_uuid: str, memo: dict[str, list[str]]) -> list[str]:
    """Return the blobs blob_uuid depends on, directly or transitively.

    The chain is memoised across one instance walk because instances
    overwhelmingly share their disks' base images: without the memo the
    same chain is re-read from object_references once per instance
    using it, which is a get_references_from and a blob hydration per
    link per instance (issue 3876).
    """
    if blob_uuid in memo:
        return memo[blob_uuid]

    chain: list[str] = []
    seen = {blob_uuid}
    disk_blob = blob.Blob.from_db(blob_uuid, suppress_failure_audit=True)
    while disk_blob:
        depends_on = disk_blob.depends_on
        if not depends_on:
            break
        # A dependency cycle should not be possible, but walking one
        # here would hang the API worker rather than return a wrong
        # answer, so stop rather than trust that.
        if depends_on in seen:
            break
        seen.add(depends_on)
        chain.append(depends_on)
        disk_blob = blob.Blob.from_db(
            depends_on, suppress_failure_audit=True)

    memo[blob_uuid] = chain
    return chain


def instance_blob_usage(node=None):
    """Map blob uuid to the uuids of healthy instances using that blob.

    Walks every healthy instance (optionally filtered to one node) exactly
    once, recording the blobs each disk references directly and via its
    dependency chain. Callers that need usage for many blobs -- the
    cluster wide cleanup loop, and every API handler which renders more
    than one blob -- must use this rather than calling
    instance_usage_for_blob_uuid() per blob: the per-blob form repeats
    the instance walk, and its per-disk block_devices and dependency
    chain reads, for every single blob (issues 3502 and 3876).

    Every key is a blob an instance actually names. A disk with no
    backing blob contributes nothing, so a caller may treat each key as a
    blob uuid without re-checking it.
    """
    filters = []
    if node:
        filters.append(partial(placement_filter, node))

    usage: dict[str, list[str]] = defaultdict(list)
    chains: dict[str, list[str]] = {}
    for inst in Instances(filters, prefilter='healthy'):
        # inst.block_devices isn't populated until the instance is created,
        # so it may not be ready yet. This means we will miss instances
        # which have been requested but not yet started.
        inst_uuid = str(inst.uuid)
        in_use: set[str] = set()
        for d in inst.block_devices.get('devices', []):
            # The key being present is not the same question as there being
            # a blob. _populate_block_devices() writes 'blob_uuid': None for
            # every extra disk which has no backing blob -- a blank data disk
            # is the common case -- so a key test here let None into the map
            # as though it were a blob uuid. The cleaner's recovery loop then
            # walked it to its data loss branch and told a tenant a running
            # instance had lost its backing blob (issue 5295).
            disk_blob_uuid = d.get('blob_uuid')
            if not disk_blob_uuid:
                continue

            # This blob is in direct use...
            in_use.add(disk_blob_uuid)

            # ...and so is everything in its dependency chain.
            in_use.update(_blob_dependency_chain(disk_blob_uuid, chains))

        for blob_uuid in in_use:
            usage[blob_uuid].append(inst_uuid)

    return dict(usage)


def instance_usage_for_blob_uuid(blob_uuid, node=None):
    return instance_blob_usage(node=node).get(str(blob_uuid), [])
