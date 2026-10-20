"""Pulse: the receiver side of a heartbeat (the Gateway watching a Downloader or a Barrel)."""

import time
from dataclasses import dataclass, field


@dataclass
class Pulse:
    """The last heartbeat seen from one Downloader or Barrel."""

    last: float = field(default_factory=time.monotonic)  # monotonic time of the last heartbeat
    report: dict = None  # what the sender reported with it (Downloaders only)

    def beat(self, report=None):
        self.last = time.monotonic()
        self.report = report

    def alive(self, silence_limit):
        return time.monotonic() - self.last <= silence_limit

    def stop(self):
        """Count as dead until the next beat()."""
        self.last = float("-inf")
