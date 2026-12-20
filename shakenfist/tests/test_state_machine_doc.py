# Copyright 2026 Michael Still and contributors

"""Every state diagram on the page must match its state_targets map.

docs/developer_guide/state_machine.md is the published description of
which transitions each object type may make, and the mermaid block in
each section is the part a reader trusts without reading any code.
Nothing was comparing those blocks to the state_targets maps the runtime
actually enforces, except for Agent Operations: the rest agreed by luck,
and a state added to an object without a matching edge in the diagram, or
an edge drawn in the diagram which _state_update() would refuse, was
invisible to a reviewer who was not reading both files side by side.
check-doc-anchors checks that the page's links resolve, not what it
draws.

That drift is worth a test rather than a review item because both
directions of it are expensive. An edge in the code and not the diagram
is an undocumented transition, which for a terminal state means a
client is never told the state exists; an edge in the diagram and not
the code is a transition the documentation promised and
InvalidStateException refuses. The Agent Operations check found the
first kind the moment it was widened to the whole page: four object
types permit `error -> error` and no diagram drew it, while the page's
prose about retrying a failed delete rested on exactly that edge
(issue 5330).

What this still does not check is the object types the page does not
document at all -- IPAM, namespace keys, managed executables and the
cluster operations, each of which has a state_targets map and no
section. Nothing here says they should have one; the page is the
authority on which types it covers, and widening it to them is a
documentation decision rather than a drift this test can see.
"""

import os
import re

from shakenfist.artifact import Artifact
from shakenfist.blob import Blob
from shakenfist.instance import Instance
from shakenfist.mapping_rule import MappingRule
from shakenfist.namespace import Namespace
from shakenfist.namespace_claim import NamespaceClaim
from shakenfist.network.interface import NetworkInterface
from shakenfist.network.network import Network
from shakenfist.node import Node
from shakenfist.operations.agentoperation import AgentOperation
from shakenfist.tests import base
from shakenfist.trusted_issuer import TrustedIssuer
from shakenfist.upload import Upload


#: The object whose state_targets each section of the page draws. Every
#: section which contains a diagram must appear here, which is what makes
#: a new section arrive audited instead of unaudited.
SECTIONS = {
    'Agent Operations': AgentOperation,
    'Artifacts': Artifact,
    'Blobs': Blob,
    'Instances': Instance,
    'Mapping Rules': MappingRule,
    'Namespace Claims': NamespaceClaim,
    'Namespaces': Namespace,
    'Networks': Network,
    'Network Interfaces': NetworkInterface,
    'Nodes': Node,
    'Trusted Issuers': TrustedIssuer,
    'Upload': Upload,
}

#: `  initial --> queued`, or `  [*] --> initial`. A mermaid state name
#: cannot contain whitespace, which is what makes this safe to anchor.
_EDGE = re.compile(r'^(\S+)\s+-->\s+(\S+)$')

_HEADING = re.compile(r'^(#+)\s+(.*)$')

#: mermaid's own name for the start and end pseudo-states. state_targets
#: spells the same two things as the None key and a None value.
_PSEUDO_STATE = '[*]'


def _doc_path():
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(os.path.dirname(here))
    return os.path.join(root, 'docs', 'developer_guide', 'state_machine.md')


def _state_name(name):
    """One mermaid node name as state_targets spells it.

    The page replaces the hyphen in names like `delete-wait` with an
    underscore, because the diagram renderer will not take it. No state
    value in the tree contains an underscore -- asserted below, since it
    is what makes this substitution unambiguous rather than a guess.
    """
    if name == _PSEUDO_STATE:
        return None
    return name.replace('_', '-')


def parse_diagrams(text):
    """The (from, to) edges of each section's stateDiagram-v2 block.

    The start and end pseudo-states are returned as None, so a result can
    be compared directly with a state_targets map, where the same two are
    the None key and a None value.

    Raises ValueError on anything which would make a comparison vacuous
    rather than failing: a diagram no section owns, a second diagram in a
    section whose edges would silently merge with the first, or an edge
    line this parser does not understand. A parser which quietly matched
    nothing would make every comparison below pass.
    """
    diagrams = {}
    section = None
    in_diagram = False
    found_header = False

    for line in text.splitlines():
        stripped = line.strip()

        heading = _HEADING.match(stripped)
        if heading and not in_diagram:
            depth = len(heading.group(1))
            if depth == 1:
                section = None
            elif depth == 2:
                section = heading.group(2).strip()
            # A deeper heading stays inside the section which owns it.
            continue

        if stripped.startswith('```'):
            if in_diagram:
                in_diagram = False
            elif stripped == '```mermaid':
                if section is None:
                    raise ValueError(
                        'a diagram in %s is not inside a section' %
                        _doc_path())
                in_diagram = True
                found_header = False
            continue

        if not in_diagram:
            continue

        if stripped == 'stateDiagram-v2':
            if section in diagrams:
                raise ValueError(
                    'the "%s" section of %s has two stateDiagram-v2 blocks, '
                    'so their edges cannot be told apart'
                    % (section, _doc_path()))
            diagrams[section] = set()
            found_header = True
            continue

        if not found_header:
            # A fenced mermaid block of some other diagram type.
            continue

        matched = _EDGE.match(stripped)
        if matched:
            diagrams[section].add(
                tuple(_state_name(name) for name in matched.groups()))
        elif '-->' in stripped:
            raise ValueError(
                'this parser does not understand the edge "%s" in the %s '
                'section of %s' % (stripped, section, _doc_path()))

    return diagrams


def targets_to_edges(state_targets):
    """The same (from, to) set, built from a state_targets map.

    The maps spell a terminal state as None, as an empty tuple, or by
    leaving the state out entirely, and a state with one target as a
    parenthesised string rather than a one element tuple.
    transition_permitted() normalises all of those, so this does too --
    iterating a bare string would otherwise compare one edge per
    character.
    """
    edges = set()
    for state, targets in state_targets.items():
        if isinstance(targets, str):
            targets = (targets,)
        if not targets:
            # A state with nowhere to go, which the diagram draws as an
            # edge to the end pseudo-state.
            edges.add((state, None))
            continue
        for target in targets:
            edges.add((state, target))
    return edges


def render(edges):
    """Edges as the diagram spells them, for a failure message."""
    return ', '.join(sorted(
        '%s --> %s' % (frm or _PSEUDO_STATE, to or _PSEUDO_STATE)
        for (frm, to) in edges))


class StateMachineDocTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        with open(_doc_path()) as f:
            self.documented = parse_diagrams(f.read())

    def test_every_diagram_was_parsed(self):
        """The parse is the part of this test most likely to rot.

        A heading rename, a fence which stops saying mermaid, or a
        mermaid dialect which draws an edge differently would make the
        comparisons below vacuous rather than failing, which is the worst
        outcome a consistency check can have. parse_diagrams() raises on
        the shapes it cannot read; these are the assertions for blocks
        which were found but whose edges were not.
        """
        # The names rather than the mapping, so a missing section reports
        # the sections which were found and not every edge of each.
        parsed = sorted(self.documented)

        for section in SECTIONS:
            self.assertIn(
                section, parsed,
                'the "%s" section of %s has no stateDiagram-v2 block'
                % (section, _doc_path()))
            self.assertNotEqual(
                set(), self.documented[section],
                'no edges were recognised in the %s diagram' % section)
            self.assertTrue(
                any(frm is None for (frm, _) in self.documented[section]),
                'the start pseudo-state edge of the %s diagram was not '
                'recognised, so its parse is not comparable with '
                'state_targets' % section)

        # Not every diagram has an end pseudo-state -- a node returns
        # from deleted rather than being hard deleted -- so this is
        # asserted of the page rather than of each section.
        self.assertTrue(
            any(to is None
                for edges in self.documented.values() for (_, to) in edges),
            'no end pseudo-state edge was recognised anywhere on the page')

    def test_every_diagram_has_an_owner(self):
        """A section which draws a state machine names the object it draws.

        Without this the page could grow a diagram nothing compares,
        which is the state the whole page was in before this test was
        widened past Agent Operations.
        """
        self.assertEqual(
            set(), set(self.documented) - set(SECTIONS),
            'these sections of %s draw a state diagram which no object in '
            'SECTIONS claims, so nothing checks them: %s'
            % (_doc_path(), ', '.join(sorted(
                set(self.documented) - set(SECTIONS)))))

    def test_no_state_name_contains_an_underscore(self):
        """What makes the diagram's underscores unambiguous.

        The page spells `delete-wait` as `delete_wait` because the
        renderer will not take the hyphen, and _state_name() undoes that
        substitution. A state value which genuinely contained an
        underscore would be mangled by it, so the premise is pinned here
        rather than assumed.
        """
        for section, obj in SECTIONS.items():
            for (frm, to) in targets_to_edges(obj.state_targets):
                for name in (frm, to):
                    if name is None:
                        continue
                    self.assertNotIn(
                        '_', name,
                        'the %s state "%s" contains an underscore, which the '
                        'diagram parse cannot tell from a hyphen the renderer '
                        'refused' % (section, name))

    def test_every_diagram_is_the_state_machine(self):
        drifted = []
        for section, obj in SECTIONS.items():
            documented = self.documented.get(section, set())
            declared = targets_to_edges(obj.state_targets)
            if documented == declared:
                continue
            drifted.append(
                '%s: only in %s.state_targets: %s; only in the diagram: %s'
                % (section, obj.__name__,
                   render(declared - documented) or 'none',
                   render(documented - declared) or 'none'))

        self.assertEqual(
            [], drifted,
            'these state diagrams in %s describe different transitions from '
            'the state_targets maps they draw. %s'
            % (_doc_path(), ' | '.join(drifted)))
