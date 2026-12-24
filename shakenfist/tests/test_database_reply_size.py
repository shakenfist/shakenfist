# Copyright 2026 Michael Still and contributors

"""Tests for the sf-database reply-size histogram.

Replies from this tier outgrew grpcio's 4MiB default receive cap and the
cap was raised rather than the replies bounded, so nothing says how
large a reply gets or whether any reply is failing now. These cover the
instrument which answers that: an interceptor which wraps the handler's
response serialiser and records the length of the bytes the framework
was going to produce anyway.

The measurement is server side on purpose, and the oversized case below
is why: a reply too large for the client to receive is exactly the one
worth knowing about, and the client never sees its size.
"""

import ast
import concurrent.futures
import inspect
import math
from unittest import mock

import grpc
from grpc_health.v1 import health
from grpc_health.v1 import health_pb2
from grpc_health.v1 import health_pb2_grpc

from shakenfist.daemons.database import main
from shakenfist.protos import database_pb2
from shakenfist.tests import base


# Past the receive cap SF's clients run with, so the sample lands above
# the last boundary rather than in it. One uuid rather than many because
# the field's content is irrelevant and a million short strings costs
# real time to build.
OVERSIZED_UUID = 'x' * 33554432


def _samples(operation):
    """The histogram's buckets for one operation, keyed by boundary.

    Returns (buckets, count, sum), where buckets maps each boundary to
    its cumulative count and uses math.inf for +Inf. The 'le' labels are
    Go-formatted floats ('3.3554432e+07'), so they are parsed rather
    than matched as text.
    """
    buckets = {}
    observations = None
    total = None
    for metric in main.REPLY_BYTES.collect():
        for sample in metric.samples:
            if sample.labels.get('operation') != operation:
                continue
            if sample.name.endswith('_bucket'):
                le = sample.labels['le']
                boundary = math.inf if le == '+Inf' else float(le)
                buckets[boundary] = sample.value
            elif sample.name.endswith('_count'):
                observations = sample.value
            elif sample.name.endswith('_sum'):
                total = sample.value
    return buckets, observations, total


class ReplySizeInterceptorTestCase(base.ShakenFistTestCase):
    """The best-effort posture, without standing a server up."""

    def _hcd(self, method='/shakenfist.protos.DatabaseService/GetNode'):
        return mock.Mock(method=method, invocation_metadata=[])

    def test_a_streaming_handler_is_untouched(self):
        # Of DatabaseService none are, but the health service's Watch is.
        handler = grpc.unary_stream_rpc_method_handler(
            lambda request, context: iter([]))

        self.assertIs(
            handler,
            main._ReplySizeInterceptor().intercept_service(
                lambda hcd: handler, self._hcd()))

    def test_an_unwrappable_handler_still_serves_the_call(self):
        # Never raise on the RPC path: a metric must not be able to take
        # the database tier down.
        sentinel = object()

        self.assertIs(
            sentinel,
            main._ReplySizeInterceptor().intercept_service(
                lambda hcd: sentinel, self._hcd()))

    def test_a_missing_handler_is_passed_through(self):
        self.assertIsNone(
            main._ReplySizeInterceptor().intercept_service(
                lambda hcd: None, self._hcd()))

    def test_the_request_deserializer_is_preserved(self):
        # The wrapper replaces the handler, so the server must still be
        # able to decode a request through it.
        handler = grpc.unary_unary_rpc_method_handler(
            lambda request, context: request,
            request_deserializer=lambda b: b,
            response_serializer=lambda b: b)

        wrapped = main._ReplySizeInterceptor().intercept_service(
            lambda hcd: handler, self._hcd())

        self.assertIs(handler.request_deserializer,
                      wrapped.request_deserializer)
        self.assertIs(handler.unary_unary, wrapped.unary_unary)
        self.assertIsNot(handler.response_serializer,
                         wrapped.response_serializer)


class ReplySizeOverARealServerTestCase(base.ShakenFistTestCase):
    """The interceptor against a real gRPC server, end to end.

    A mocked continuation cannot show any of what matters here. The
    serialiser runs inside the framework, whether it runs at all for a
    non-OK status is grpcio's decision, and the oversized case needs a
    real transport to refuse the reply at the client while the server
    has already measured it.

    Each test drives its own method name so that its operation label is
    its own: the histogram lives on the default registry and so is
    shared by every test in the worker process.

    A real reply message is used rather than a pass-through byte
    serialiser, because an identity serialiser cannot tell a wrapper
    which returns the serialised bytes from one which returns the
    message it was handed -- and that mistake would put the wrong thing
    on the wire for every reply this tier sends.
    """

    def setUp(self):
        super().setUp()
        self.serialised = {}
        self.server = grpc.server(
            concurrent.futures.ThreadPoolExecutor(max_workers=1),
            interceptors=[main._ReplySizeInterceptor()])
        self.server.add_generic_rpc_handlers((
            grpc.method_handlers_generic_handler(
                'shakenfist.protos.DatabaseService', {
                    name: grpc.unary_unary_rpc_method_handler(
                        behaviour,
                        request_deserializer=(
                            database_pb2.GetObjectsByStateRequest.FromString),
                        response_serializer=(
                            database_pb2.GetObjectsByStateReply
                            .SerializeToString))
                    for name, behaviour in (
                        ('ReplySizeSmall', self._small),
                        ('ReplySizeEcho', self._echo),
                        ('ReplySizeOversized', self._oversized),
                        ('ReplySizeNotFound', self._not_found),
                        ('ReplySizeAborted', self._aborted))}),))
        health_servicer = health.HealthServicer()
        health_pb2_grpc.add_HealthServicer_to_server(
            health_servicer, self.server)
        health_servicer.set('', health_pb2.HealthCheckResponse.SERVING)
        self.port = self.server.add_insecure_port('127.0.0.1:0')
        self.server.start()
        self.addCleanup(lambda: self.server.stop(grace=0).wait())
        self.channel = self._make_channel()

    def _make_channel(self, options=()):
        # Disable http_proxy so the loopback connection is not routed
        # through any ambient proxy (CI runners typically set one).
        channel = grpc.insecure_channel(
            f'127.0.0.1:{self.port}',
            options=[('grpc.enable_http_proxy', 0), *options])
        self.addCleanup(channel.close)
        return channel

    def _call(self, name, channel=None):
        return (channel or self.channel).unary_unary(
            f'/shakenfist.protos.DatabaseService/{name}',
            request_serializer=(
                database_pb2.GetObjectsByStateRequest.SerializeToString),
            response_deserializer=database_pb2.GetObjectsByStateReply.FromString)

    def _reply(self, name, *uuids):
        """Build a reply and record what it will serialise to."""
        reply = database_pb2.GetObjectsByStateReply(object_uuids=list(uuids))
        # ByteSize() rather than len(SerializeToString()): the oversized
        # case would otherwise hold a second 32MiB buffer for no reason.
        self.serialised[name] = reply.ByteSize()
        return reply

    def _small(self, request, context):
        return self._reply(
            'ReplySizeSmall', *[f'uuid-{index:030d}' for index in range(10)])

    def _echo(self, request, context):
        return self._reply('ReplySizeEcho', *request.state_values)

    def _oversized(self, request, context):
        return self._reply('ReplySizeOversized', OVERSIZED_UUID)

    def _not_found(self, request, context):
        context.set_code(grpc.StatusCode.NOT_FOUND)
        context.set_details('no such object type')
        return self._reply('ReplySizeNotFound', 'uuid-0')

    def _aborted(self, request, context):
        context.abort(grpc.StatusCode.NOT_FOUND, 'no such object type')

    def test_a_small_reply_lands_in_the_expected_bucket(self):
        reply = self._call('ReplySizeSmall')(
            database_pb2.GetObjectsByStateRequest(), timeout=30)

        self.assertEqual(10, len(reply.object_uuids))
        buckets, count, total = _samples('ReplySizeSmall')
        self.assertEqual(1, count)
        self.assertEqual(self.serialised['ReplySizeSmall'], total)
        self.assertEqual(0, buckets[256])
        self.assertEqual(1, buckets[1024])
        self.assertEqual(1, buckets[math.inf])

    def test_the_reply_is_not_altered(self):
        # The serialiser's return value is the message on the wire: a
        # wrapper which returns the message it was handed, rather than
        # the bytes the serialiser produced, corrupts every reply from
        # the tier. So this asserts what the client deserialised, not
        # merely that a metric moved.
        uuids = ['first-uuid', 'second-uuid', 'third-uuid']

        reply = self._call('ReplySizeEcho')(
            database_pb2.GetObjectsByStateRequest(state_values=uuids),
            timeout=30)

        self.assertEqual(uuids, list(reply.object_uuids))
        self.assertEqual(self.serialised['ReplySizeEcho'],
                         _samples('ReplySizeEcho')[2])

    def test_a_reply_the_client_cannot_receive_is_still_recorded(self):
        # The whole reason the measurement is server side. The client
        # learns only that the reply was too large; the server knows how
        # large, which is the number needed to decide a bound.
        capped = self._make_channel(
            [('grpc.max_receive_message_length', 1024)])

        caught = self.assertRaises(
            grpc.RpcError, self._call('ReplySizeOversized', capped),
            database_pb2.GetObjectsByStateRequest(), timeout=60)

        self.assertEqual(grpc.StatusCode.RESOURCE_EXHAUSTED, caught.code())
        buckets, count, total = _samples('ReplySizeOversized')
        self.assertEqual(1, count)
        self.assertEqual(self.serialised['ReplySizeOversized'], total)
        self.assertLess(33554432, total)
        # Above the raised cap, so above the last boundary.
        self.assertEqual(0, buckets[33554432])
        self.assertEqual(1, buckets[math.inf])

    def test_a_non_ok_status_still_records_the_serialised_reply(self):
        # Observed, not assumed: grpcio calls the response serialiser
        # when a handler sets a non-OK code with set_code() and returns,
        # so the reply behind a failed read is measured like any other.
        caught = self.assertRaises(
            grpc.RpcError, self._call('ReplySizeNotFound'),
            database_pb2.GetObjectsByStateRequest(), timeout=30)
        self.assertEqual(grpc.StatusCode.NOT_FOUND, caught.code())

        buckets, count, total = _samples('ReplySizeNotFound')
        self.assertEqual(1, count)
        self.assertEqual(self.serialised['ReplySizeNotFound'], total)
        self.assertEqual(1, buckets[256])

    def test_an_aborted_call_records_nothing(self):
        # The other half of the same observation: context.abort() raises
        # out of the handler, so there is no reply to serialise and
        # nothing for the wrapper to measure. The histogram therefore
        # counts replies sent, not calls served -- a reader comparing it
        # with database_requests_total will see fewer.
        caught = self.assertRaises(
            grpc.RpcError, self._call('ReplySizeAborted'),
            database_pb2.GetObjectsByStateRequest(), timeout=30)
        self.assertEqual(grpc.StatusCode.NOT_FOUND, caught.code())

        self.assertEqual(({}, None, None), _samples('ReplySizeAborted'))

    def test_a_health_rpc_records_nothing(self):
        # Health checks are skipped to keep the operation label bounded
        # to DatabaseService, as the caller-metrics interceptor does.
        stub = health_pb2_grpc.HealthStub(self.channel)

        self.assertEqual(
            health_pb2.HealthCheckResponse.SERVING,
            stub.Check(health_pb2.HealthCheckRequest(service=''),
                       timeout=30).status)

        self.assertEqual(({}, None, None), _samples('Check'))


class ReplySizeHistogramTestCase(base.ShakenFistTestCase):
    def test_the_two_caps_are_bucket_boundaries(self):
        # A histogram's buckets cannot be changed without discarding the
        # series' history, and these two are the whole point of the
        # layout: the count above 4194304 is replies which would have
        # failed before the receive cap was raised, and the count above
        # 33554432 is replies failing now.
        # Read from the histogram rather than from collect(), which
        # emits no buckets until some operation has been observed.
        boundaries = main.REPLY_BYTES._upper_bounds

        self.assertIn(4194304, boundaries)
        self.assertIn(33554432, boundaries)
        self.assertEqual(math.inf, boundaries[-1])

    def test_the_only_label_is_operation(self):
        # caller_daemon would multiply the series count by the size of
        # KNOWN_CALLERS for a question nobody asks: a reply's size is a
        # property of the result set, not of who asked for it.
        self.assertEqual(('operation',), main.REPLY_BYTES._labelnames)


class ReplySizeInterceptorRegisteredTestCase(base.ShakenFistTestCase):
    def test_main_registers_the_interceptor(self):
        # The interceptor tests build their own servers, so none would
        # notice main() ceasing to install it; the metric would simply
        # never be emitted.
        tree = ast.parse(inspect.getsource(main.main))
        registered = set()
        for node in ast.walk(tree):
            if (isinstance(node, ast.keyword) and node.arg == 'interceptors'
                    and isinstance(node.value, ast.List)):
                for elt in node.value.elts:
                    if isinstance(elt, ast.Call) and isinstance(elt.func, ast.Name):
                        registered.add(elt.func.id)

        self.assertIn('_ReplySizeInterceptor', registered)
