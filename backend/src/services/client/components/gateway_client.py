"""GatewayClient: calls a Gateway, going on to the next one and retrying when they do not answer.

Layer 2 (client component). This is the client side of the Gateway's failover: the user never sees a Gateway that is
down, has no barrels or is at its call limit, as long as another one of the client's Gateways answers.
"""

import time

import grpc

from services.common.rpc.stubs import Stubs
from stubs.proto import googol_pb2_grpc

#: gRPC codes after which the next Gateway is tried: no answer, "no active barrels", or at its GATEWAY_MAX_THREADS.
DOWN = (grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.DEADLINE_EXCEEDED, grpc.StatusCode.RESOURCE_EXHAUSTED)


class GatewayClient:
    """Calls the client's Gateways in order until one answers.

    Attributes:
        gateways (Callable[[], list[str]]): The client's Gateways right now (the config is re-read).
        timeout (float): Seconds per call.
        rounds (int): Times every Gateway is tried before giving up; the pause between rounds grows (1 s, 2 s).
        stubs (Stubs): One GatewayStub per Gateway.
    """

    def __init__(self, gateways, timeout, rounds=3):
        """Call the Gateways gateways() gives at each call.

        Args:
            gateways (Callable[[], list[str]]): The client's Gateways right now (host:port).
            timeout (float): Seconds per call.
            rounds (int): Times every Gateway is tried before giving up.
        """
        self.gateways = gateways
        self.timeout = timeout
        self.rounds = rounds
        self.stubs = Stubs(googol_pb2_grpc.GatewayStub)

    def call(self, method, request):
        """Call a method on the first Gateway that answers.

        A Gateway failing with a code in DOWN is skipped; after ``rounds`` rounds over every Gateway the last error is
        raised. Any other error is raised at once.

        Args:
            method (str): Gateway RPC name, e.g. "Search".
            request (google.protobuf.message.Message): Its request.

        Returns:
            google.protobuf.message.Message: The Gateway's answer.

        Raises:
            grpc.RpcError: No Gateway answered (the last error), or one answered with another error.
            RuntimeError: There is no Gateway in the config.
        """
        last = None
        for attempt in range(self.rounds):
            for address in self.gateways():
                try:
                    return getattr(self.stubs.get(address), method)(request, timeout=self.timeout)
                except grpc.RpcError as e:
                    if e.code() not in DOWN:
                        raise
                    last = e
            if attempt < self.rounds - 1:
                time.sleep(attempt + 1)
        if last is None:
            raise RuntimeError("no Gateway in the config (GATEWAYS)")
        raise last

    def watch(self, method, request):
        """Follow a server-streaming method, moving to the next Gateway when the stream breaks.

        The stream has no deadline (it lasts until the caller stops). A Gateway failing with a code in DOWN, mid
        stream or at the start, is skipped; ``rounds`` rounds over every Gateway without a single message and the last
        error is raised. Any message received gives a fresh ``rounds``. Closing the generator (or Ctrl+C in the loop
        that reads it) cancels the call.

        Args:
            method (str): Gateway RPC name, e.g. "WatchStats".
            request (google.protobuf.message.Message): Its request.

        Yields:
            google.protobuf.message.Message: Each message the Gateway streams.

        Raises:
            grpc.RpcError: No Gateway streamed (the last error), or one failed with another error.
            RuntimeError: There is no Gateway in the config.
        """
        last = None
        rounds = 0
        while rounds < self.rounds:
            rounds += 1
            for address in self.gateways():
                call = getattr(self.stubs.get(address), method)(request)
                try:
                    for message in call:
                        rounds = 0
                        yield message
                except grpc.RpcError as e:
                    if e.code() not in DOWN:
                        raise
                    last = e
                finally:
                    call.cancel()
            if rounds < self.rounds:
                time.sleep(rounds)
        if last is None:
            raise RuntimeError("no Gateway in the config (GATEWAYS)")
        raise last
