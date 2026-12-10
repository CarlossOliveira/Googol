"""GatewayClient: calls a Gateway, going on to the next one and retrying when they do not answer.

Layer 2 (client component). This is the client side of the Gateway's failover: the user never sees a Gateway that is
down, has no barrels or is at its call limit, as long as another one of the client's Gateways answers.
"""

import time
from collections.abc import Callable, Generator
from typing import Literal, overload

import grpc
from google.protobuf import empty_pb2
from google.protobuf.message import Message

from services.common.rpc.stubs import RECONNECT_BACKOFF, Stubs
from stubs.proto import googol_pb2, googol_pb2_grpc

#: gRPC codes after which the next Gateway is tried: no answer, "no active barrels", or at its GATEWAY_MAX_THREADS.
DOWN = (grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.DEADLINE_EXCEEDED, grpc.StatusCode.RESOURCE_EXHAUSTED)


class GatewayClient:
    """Calls the client's Gateways in order until one answers."""

    def __init__(
        self,
        gateways: Callable[[], list[str]],
        timeout: float,
        rounds: int = 3,
        pause_max: float = 10,
        reconnect_backoff: float = RECONNECT_BACKOFF,
    ) -> None:
        """Call the Gateways gateways() gives at each call.

        Args:
            pause_max (float): Seconds: the longest pause between rounds (it doubles from 1 s up to this).
            reconnect_backoff (float): Seconds between two tries to reconnect to a Gateway that is down.
        """
        self.gateways = gateways
        self.timeout = timeout
        self.rounds = rounds
        self.pause_max = pause_max
        self.stubs = Stubs(googol_pb2_grpc.GatewayStub, reconnect_backoff)

    @overload
    def call(self, method: Literal["IndexUrl"], request: googol_pb2.UrlRequest) -> googol_pb2.IndexUrlResponse: ...

    @overload
    def call(self, method: Literal["Search"], request: googol_pb2.SearchRequest) -> googol_pb2.SearchResponse: ...

    @overload
    def call(self, method: Literal["Inlinks"], request: googol_pb2.UrlRequest) -> googol_pb2.InlinksResponse: ...

    @overload
    def call(self, method: Literal["Stats"], request: empty_pb2.Empty) -> googol_pb2.StatsResponse: ...

    def call(self, method: str, request: Message) -> Message:
        """Call a method on the first Gateway that answers.

        A Gateway failing with a code in DOWN is skipped; after ``rounds`` rounds over every Gateway, with an
        exponential pause between rounds (1 s, 2 s, 4 s... up to ``pause_max``), the last error is raised. Any other
        error is raised at once.

        Raises:
            grpc.RpcError: No Gateway answered (the last error), or one answered with another error.
            RuntimeError: There is no Gateway in the config.
        """
        last = None
        for attempt in range(self.rounds):
            for address in self.gateways():
                try:
                    reply: Message = getattr(self.stubs.get(address), method)(request, timeout=self.timeout)
                    return reply
                except grpc.RpcError as e:
                    if e.code() not in DOWN:
                        raise
                    last = e
            if attempt < self.rounds - 1:
                time.sleep(min(2**attempt, self.pause_max))
        if last is None:
            raise RuntimeError("no Gateway in the config (GATEWAYS)")
        raise last

    def watch(self, method: Literal["WatchStats"], request: empty_pb2.Empty) -> Generator[googol_pb2.StatsResponse]:
        """Follow a server-streaming method, moving to the next Gateway when the stream breaks.

        The stream has no deadline (it lasts until the caller stops). A Gateway failing with a code in DOWN, mid
        stream or at the start, is skipped; ``rounds`` rounds over every Gateway without a single message and the last
        error is raised. Any message received gives a fresh ``rounds`` and restarts the pauses, which are exponential
        like those of ``call``. Closing the generator (or Ctrl+C in the loop that reads it) cancels the call.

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
                time.sleep(min(2 ** (max(rounds, 1) - 1), self.pause_max))
        if last is None:
            raise RuntimeError("no Gateway in the config (GATEWAYS)")
        raise last
