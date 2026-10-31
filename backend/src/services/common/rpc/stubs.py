"""Stubs: one gRPC stub per address, created the first time that address is used.

Layer 1 (common): the stub class comes from the caller, so this knows nothing about Gateways or Barrels.
"""

import threading

import grpc

#: Seconds between two tries to reconnect to a server that is down, when the caller does not say
#: (``RECONNECT_BACKOFF``). gRPC's own pause grows up to 120 s, so a process that came back was not reached for minutes.
#: gRPC also gives each connection attempt this long, so keep it at 1 s or more on slow links.
RECONNECT_BACKOFF = 1.0


def channel_options(reconnect_backoff=RECONNECT_BACKOFF):
    """Return the channel options that make gRPC retry a server that is down at a fixed pace.

    Args:
        reconnect_backoff (float): Seconds between two tries to connect (gRPC adds a little jitter).

    Returns:
        list[tuple[str, int]]: The options for ``grpc.insecure_channel``.
    """
    milliseconds = int(reconnect_backoff * 1000)
    return [
        ("grpc.initial_reconnect_backoff_ms", milliseconds),
        ("grpc.min_reconnect_backoff_ms", milliseconds),
        ("grpc.max_reconnect_backoff_ms", milliseconds),
    ]


class Stubs:
    """A cache of stubs, one per address. Thread-safe; gRPC channels are thread-safe too, so threads share them.

    Attributes:
        stub_class (type): The generated stub class, e.g. ``googol_pb2_grpc.BarrelStub``.
        reconnect_backoff (float): Seconds between two tries to reconnect a channel whose server is down.
        lock (threading.Lock): Guards stubs.
        stubs (dict[str, object]): The stub of each host:port.
    """

    def __init__(self, stub_class, reconnect_backoff=RECONNECT_BACKOFF):
        """Start empty.

        Args:
            stub_class (type): The generated stub class, e.g. ``googol_pb2_grpc.BarrelStub``.
            reconnect_backoff (float): Seconds between two tries to reconnect a channel whose server is down.
        """
        self.stub_class = stub_class
        self.reconnect_backoff = reconnect_backoff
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
                channel = grpc.insecure_channel(address, options=channel_options(self.reconnect_backoff))
                self.stubs[address] = self.stub_class(channel)
            return self.stubs[address]
