# Copyright 2026 Michael Still and contributors
"""Read delivery out of ping's statistics line, rather than out of its text.

The networking tests prove two different things with ``ping``, and the
difference matters.

Inside a virtual network both ends are ours: the packets cross the
hypervisors' bridges and the VXLAN mesh and nothing else, so every reply
is expected and a single drop is a defect worth failing a job for. Those
tests keep asserting ``' 0% packet'`` against ping's own text.

One ping leaves the cluster, to prove NAT works. Its packets cross the
nested CI cluster, the under-cloud and the real internet, and a merge
group runs several nested clusters on the one under-cloud. Out there a
mid-stream drop is weather, not a defect, and a zero-loss assertion over
it fails jobs on clusters which are fine -- which is what #4148 is: one
of three replies lost, with seq 1 and seq 3 both answered, reported as a
broken NAT path.

What "NAT works" means is that a reply came back. That is a statement
about the counts in ping's statistics line, so the counts are what this
module reads. It is deliberately not asserted from ping's exit status,
which encodes the same fact -- zero replies is its only non-error
failure -- in a way that says nothing when it fails and cannot report
partial loss on a pass.

This module imports nothing from the rest of the suite and nothing from
``shakenfist_client``, for the reason ``accounting.py`` and ``sizing.py``
each give for themselves: ``shakenfist/tests/tools/test_ci_ping_delivery.py``
loads it by path and exercises it on every pull request, while cluster
CI only runs in the merge queue. A predicate which decides whether a
networking job passes is worth checking somewhere cheaper than there.
"""

import re


# ping's own summary line. The counts are read rather than the
# percentage because the percentage is what the test used to assert and
# is a derived figure: "33.3333% packet loss" and "0 received" need
# different verdicts, and the counts say which is which without parsing
# a float. Tolerant of the ``+N errors`` field iputils inserts between
# the received count and the loss percentage when a reply came back as
# an ICMP error, because that run still delivered what it delivered.
#
# The received count's "packets" is optional because busybox and toybox
# print "3 packets received" where iputils prints "3 received", and the
# CI guest image is not a thing this module should have an opinion
# about. The assertion this replaced ("' 0% packet'") was portable
# across both by accident, and losing that portability silently would
# report "ping did not run at all" on a run where NAT worked.
STATISTICS_RE = re.compile(
    r'(?P<transmitted>\d+) packets transmitted, '
    r'(?P<received>\d+) (?:packets )?received')


def delivery(output):
    """How many packets a ping transmitted and how many came back.

    Returns ``(transmitted, received)``, or ``None`` when there is no
    statistics line at all -- which is ping not running rather than ping
    losing packets: an unresolvable name, an unreachable network, or a
    command which never started. A caller has to tell that from total
    loss, because they need different failure messages and only one of
    them is about the network under test.

    ``output`` is both of the command's streams, because ping writes the
    diagnostics behind that ``None`` to stderr and the statistics line
    to stdout. A caller passing stdout alone would have a ``None`` arm
    it could never reach for the reasons it documents.
    """
    found = STATISTICS_RE.search(output or '')
    if not found:
        return None
    return (int(found.group('transmitted')), int(found.group('received')))
