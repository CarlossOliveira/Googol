"""Publisher: sends crawled pages to the barrels."""

import grpc

from stubs.proto import googol_pb2, googol_pb2_grpc


class Publisher:
    """One BarrelStub per barrel (gRPC channels are thread-safe, so every worker shares them)."""

    def __init__(self, addresses, timeout):
        self.timeout = timeout  # seconds a barrel may take to accept a page before it counts as failed
        self.stubs = {address: googol_pb2_grpc.BarrelStub(grpc.insecure_channel(address)) for address in addresses}

    def publish(self, page):
        """Send the page ({url, title, snippet, words, links}) to every barrel; returns how many accepted it."""
        # ponytail: plain one-to-many, replicas diverge if only some barrels are up; replace with reliable multicast
        ok = 0
        request = googol_pb2.Page(**page)
        for address, stub in self.stubs.items():
            try:
                stub.IndexPage(request, timeout=self.timeout)
                ok += 1
            except Exception as e:  # unreachable OR answered with an error: either way the barrel's problem, not ours
                print("barrel", address, "failed:", repr(e))
        return ok
