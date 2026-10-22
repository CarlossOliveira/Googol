"""BarrelInfo: what the Gateway knows about one barrel besides whether it is alive."""

from dataclasses import dataclass


@dataclass
class BarrelInfo:
    """A barrel's stub and answer times; guarded by Gateway.lock. Whether it is alive is the Registry's business."""

    stub: object  # BarrelStub; gRPC channels are thread-safe, so every call shares it
    seconds: float = 0.0  # total time its answers took
    calls: int = 0  # answers counted in seconds

    def record(self, seconds):
        self.seconds += seconds
        self.calls += 1

    def average_ds(self):
        """Average answer time in deciseconds."""
        return self.seconds / self.calls * 10 if self.calls else 0.0
