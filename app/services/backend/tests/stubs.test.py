"""Tests of Stubs: a channel retries a server that is down at a fixed pace, so a process that came back is reached soon."""

import tempfile
import time
import unittest
from concurrent import futures

import grpc
import helpers
from google.protobuf import empty_pb2

from services.common.rpc.stubs import Stubs, channel_options
from stubs.proto import googol_pb2_grpc

#: Seconds the server stays down, with calls failing meanwhile: gRPC's own pause would grow to more than 3 s by then.
DOWN_SECONDS = 6
#: Most seconds the restarted server may take to be reached (the pace set below is 1 s).
REACHED_WITHIN = 2.5


class ChannelOptionsTest(unittest.TestCase):
    """The options that fix the reconnect pace."""

    def test_initial_minimum_and_maximum_backoff_are_the_same_pace(self) -> None:
        """All three reconnect options carry the pace in milliseconds, so the pause never grows."""
        options = dict(channel_options(1.5))
        self.assertEqual(
            options,
            {
                "grpc.initial_reconnect_backoff_ms": 1500,
                "grpc.min_reconnect_backoff_ms": 1500,
                "grpc.max_reconnect_backoff_ms": 1500,
            },
        )


class ReconnectTest(unittest.TestCase):
    """A server that was down for a while and came back."""

    def test_restarted_server_is_reached_soon_after_a_long_outage(self) -> None:
        """After DOWN_SECONDS of failed calls, the stub from Stubs reaches the restarted server within REACHED_WITHIN s."""
        with tempfile.TemporaryDirectory() as directory:
            barrel, server, address = helpers.start_barrel(directory, "r")
            stub = Stubs(googol_pb2_grpc.BarrelStub, 1.0).get(address)
            stub.Size(empty_pb2.Empty(), timeout=2)
            server.stop(0).wait()
            down_since = time.monotonic()
            while time.monotonic() - down_since < DOWN_SECONDS:
                try:
                    stub.Size(empty_pb2.Empty(), timeout=1)
                except grpc.RpcError:
                    pass
                time.sleep(0.5)
            server = grpc.server(futures.ThreadPoolExecutor(max_workers=4))
            server.add_insecure_port(address)
            googol_pb2_grpc.add_BarrelServicer_to_server(barrel, server)
            server.start()
            back = time.monotonic()
            reached = None
            while reached is None and time.monotonic() - back < 30:
                try:
                    stub.Size(empty_pb2.Empty(), timeout=1)
                    reached = time.monotonic() - back
                except grpc.RpcError:
                    time.sleep(0.1)
            server.stop(0).wait()
            self.assertIsNotNone(reached)
            assert reached is not None  # for the type checker
            self.assertLess(reached, REACHED_WITHIN)


if __name__ == "__main__":
    unittest.main()
