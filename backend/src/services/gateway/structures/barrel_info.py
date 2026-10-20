"""BarrelInfo: everything the Gateway knows about one barrel."""

from dataclasses import dataclass

from services.common.structures.pulse import Pulse


@dataclass
class BarrelInfo:
    """Everything the Gateway knows about one barrel; guarded by Gateway.lock."""

    stub: object  # BarrelStub; gRPC channels are thread-safe, so every call shares it
    pulse: Pulse  # its last heartbeat; a barrel that failed a call is stopped until its next one
    seconds: float = 0.0  # total time its answers took
    calls: int = 0  # answers counted in seconds

    def average_ds(self):
        """Average answer time in deciseconds."""
        return self.seconds / self.calls * 10 if self.calls else 0.0
