"""Beat: the sender side of a heartbeat (Downloaders; Barrels would use it too)."""

import time
from dataclasses import dataclass


@dataclass
class Beat:
    """When to send the next heartbeat."""

    callback: object  # callable(sender, report), None = no heartbeats
    interval: float  # seconds between heartbeats
    next_at: float = 0.0  # monotonic time of the next heartbeat: 0 = right away

    def send_if_due(self, sender, make_report):
        """Send a heartbeat if the interval has passed; make_report() builds its report."""
        if self.callback is None or time.monotonic() < self.next_at:
            return
        self.callback(sender, make_report())
        self.next_at = time.monotonic() + self.interval
