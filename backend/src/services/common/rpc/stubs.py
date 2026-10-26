"""Stubs: one gRPC stub per address, created the first time that address is used.

Layer 1 (common): the stub class comes from the caller, so this knows nothing about Gateways or Barrels.
"""

import threading

import grpc


class Stubs:
    """A cache of stubs, one per address. Thread-safe; gRPC channels are thread-safe too, so threads share them.

    Attributes:
        stub_class (type): The generated stub class, e.g. ``googol_pb2_grpc.BarrelStub``.
        lock (threading.Lock): Guards stubs.
        stubs (dict[str, object]): The stub of each host:port.
    """

    def __init__(self, stub_class):
        """Start empty.

        Args:
            stub_class (type): The generated stub class, e.g. ``googol_pb2_grpc.BarrelStub``.
        """
        self.stub_class = stub_class
        self.lock = threading.Lock()
        self.stubs = {}

    def get(self, address):
        """Return the stub of an address, opening its (insecure) channel the first time.

        Args:
            address (str): host:port.

        Returns:
            object: An instance of stub_class.
        """
        with self.lock:
            if address not in self.stubs:
                self.stubs[address] = self.stub_class(grpc.insecure_channel(address))
            return self.stubs[address]
