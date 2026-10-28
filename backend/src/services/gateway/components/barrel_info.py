"""BarrelInfo: what the Gateway knows about one barrel besides whether it is alive.

Layer 2 (gateway component). Whether a barrel is alive is the Registry's business; this keeps its stub and the
answer times behind the "processing time" in the stats.
"""

from dataclasses import dataclass


@dataclass
class BarrelInfo:
    """A barrel's stub, load and answer times. Not thread-safe: guarded by Gateway.lock.

    Attributes:
        stub (object): Its BarrelStub; gRPC channels are thread-safe, so every call shares it.
        seconds (float): Total time its answers took.
        calls (int): Answers counted in seconds.
        in_flight (int): Calls sent to it that have not been answered yet (its load, for the balancing).
    """

    stub: object
    seconds: float = 0.0
    calls: int = 0
    in_flight: int = 0

    def record(self, seconds):
        """Count one answer.

        Args:
            seconds (float): How long it took.
        """
        self.seconds += seconds
        self.calls += 1

    def average_ds(self):
        """Return the average answer time.

        Returns:
            float: In deciseconds; 0.0 before the first answer.
        """
        return self.seconds / self.calls * 10 if self.calls else 0.0
