"""BarrelInfo: what the Gateway knows about one barrel besides whether it is alive.

Layer 2 (gateway component). Whether a barrel is alive is the Registry's business; this keeps its stub and the
answer times behind the "processing time" in the stats.
"""

from dataclasses import dataclass

from stubs.proto import googol_pb2_grpc


@dataclass
class BarrelInfo:
    """A barrel's stub, load and answer times. Not thread-safe: guarded by Gateway.lock."""

    stub: googol_pb2_grpc.BarrelStub
    seconds: float = 0.0
    calls: int = 0
    in_flight: int = 0

    def record(self, seconds: float) -> None:
        """Count one answer."""
        self.seconds += seconds
        self.calls += 1

    def average_ds(self) -> float:
        """Return the average answer time."""
        return self.seconds / self.calls * 10 if self.calls else 0.0
