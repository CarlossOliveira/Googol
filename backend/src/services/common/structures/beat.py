"""Beat: the sender side of a heartbeat (Downloaders; Barrels would use it too)."""

from dataclasses import dataclass


@dataclass
class Beat:
    """When to send the next heartbeat."""

    callback: object  # callable(sender, report), None = no heartbeats
    interval: float  # seconds between heartbeats
    next_at: float = 0.0  # monotonic time of the next heartbeat: 0 = right away
