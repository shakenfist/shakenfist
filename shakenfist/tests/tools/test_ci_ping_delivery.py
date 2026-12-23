# Copyright 2026 Michael Still and contributors
"""The NAT ping's verdict, decided here rather than in the merge queue.

``cluster_ci_tests/test_networking.py``'s
``test_single_virtual_networks_work`` ends by pinging 8.8.8.8 to prove
NAT works. It used to assert ``' 0% packet'`` on that ping, which made a
single dropped packet on the public internet fail the job -- #4148, where
seq 1 and seq 3 were both answered and seq 2 was not. It now asserts that
a reply came back, which is what the ping is there to establish, and
``shakenfist_ci/ping.py`` is where the counts are read out of ping's
statistics line.

Cluster CI only runs in the merge queue, so that predicate is not
exercised on a pull request at all. The samples below are therefore real
ping output, including the shapes which are easy to get wrong: the
``+N errors`` field iputils inserts between the received count and the
loss percentage, busybox's "N packets received" where iputils writes
"N received", and output with no statistics line, which is ping never
running rather than ping losing everything.

The no-statistics-line samples are what ping writes to *stderr*, which
is why the caller passes both of the command's streams to
``delivery()``: fed stdout alone it would have an arm these samples
exercise here and nothing could reach there.
"""

import importlib.util
import os

from shakenfist.tests import base


PING_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    'deploy', 'shakenfist_ci', 'ping.py')


def _load_ping():
    spec = importlib.util.spec_from_file_location(
        'shakenfist_ci_ping_under_test', PING_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ping = _load_ping()


# The capture from the #4148 occurrence, verbatim: one mid-stream drop,
# which the old assertion failed the job on.
PARTIAL_LOSS = """\
PING 8.8.8.8 (8.8.8.8) 56(84) bytes of data.
64 bytes from 8.8.8.8: icmp_seq=1 ttl=115 time=7.99 ms
64 bytes from 8.8.8.8: icmp_seq=3 ttl=115 time=13.2 ms

--- 8.8.8.8 ping statistics ---
3 packets transmitted, 2 received, 33.3333% packet loss, time 2033ms
"""

CLEAN = """\
PING 8.8.8.8 (8.8.8.8) 56(84) bytes of data.
64 bytes from 8.8.8.8: icmp_seq=1 ttl=115 time=7.99 ms
64 bytes from 8.8.8.8: icmp_seq=2 ttl=115 time=8.11 ms
64 bytes from 8.8.8.8: icmp_seq=3 ttl=115 time=13.2 ms

--- 8.8.8.8 ping statistics ---
3 packets transmitted, 3 received, 0% packet loss, time 2033ms
"""

TOTAL_LOSS = """\
PING 8.8.8.8 (8.8.8.8) 56(84) bytes of data.

--- 8.8.8.8 ping statistics ---
3 packets transmitted, 0 received, 100% packet loss, time 2047ms
"""

# iputils puts "+N errors" between the received count and the loss
# percentage when a reply came back as an ICMP error. The run still
# delivered what it delivered, so the counts must still be readable.
WITH_ERRORS = """\
PING 8.8.8.8 (8.8.8.8) 56(84) bytes of data.
From 10.0.0.1 icmp_seq=1 Destination Host Unreachable

--- 8.8.8.8 ping statistics ---
3 packets transmitted, 0 received, +3 errors, 100% packet loss, time 2042ms
"""

# busybox and toybox write "N packets received" where iputils writes
# "N received". The CI guest image is Debian today, so this is the
# sample which stops a later image change reporting a working NAT path
# as "ping did not run at all".
BUSYBOX = """\
PING 8.8.8.8 (8.8.8.8): 56 data bytes
64 bytes from 8.8.8.8: seq=0 ttl=115 time=7.990 ms
64 bytes from 8.8.8.8: seq=1 ttl=115 time=8.110 ms
64 bytes from 8.8.8.8: seq=2 ttl=115 time=13.200 ms

--- 8.8.8.8 ping statistics ---
3 packets transmitted, 3 packets received, 0% packet loss
"""

# ping which never got as far as sending anything prints no statistics
# line at all. This is not loss, and must not be reported as loss.
# These two arrive on stderr, which is why the caller reads both
# streams.
NEVER_RAN = 'ping: connect: Network is unreachable\n'

UNRESOLVABLE = 'ping: nosuchhost: Temporary failure in name resolution\n'


class PingDeliveryTestCase(base.ShakenFistTestCase):
    def test_a_clean_run_reports_every_packet(self):
        self.assertEqual((3, 3), ping.delivery(CLEAN))

    def test_partial_loss_still_reports_a_delivery(self):
        # The whole point: 2 received is a working NAT path, and the
        # caller asserts on the second figure rather than on the first
        # two being equal.
        self.assertEqual((3, 2), ping.delivery(PARTIAL_LOSS))

    def test_total_loss_reports_no_delivery(self):
        self.assertEqual((3, 0), ping.delivery(TOTAL_LOSS))

    def test_an_errors_field_does_not_hide_the_counts(self):
        self.assertEqual((3, 0), ping.delivery(WITH_ERRORS))

    def test_a_busybox_statistics_line_is_read(self):
        # "3 packets received", not "3 received". A regex pinned to
        # iputils returns None here, which the caller reports as "ping
        # did not run at all" on a run where every packet came back.
        self.assertEqual((3, 3), ping.delivery(BUSYBOX))

    def test_no_statistics_line_is_not_loss(self):
        # None rather than (0, 0), because the caller has to tell "ping
        # did not run" from "nothing came back" -- only the second is
        # about the network under test.
        self.assertIsNone(ping.delivery(NEVER_RAN))
        self.assertIsNone(ping.delivery(UNRESOLVABLE))

    def test_no_output_at_all_is_not_loss(self):
        self.assertIsNone(ping.delivery(''))
        self.assertIsNone(ping.delivery(None))
