"""Pulse: the receiver side of a heartbeat, e.g. the Gateway watching a Barrel.

Layer 1 (common). Kept per sender by a Registry.
"""

import time
from dataclasses import dataclass, field


@dataclass
class Pulse:
    """The last heartbeat seen from one sender."""

    last: float = field(default_factory=time.monotonic)
    report: dict[str, object] | None = None

    def beat(self, report: dict[str, object] | None = None) -> None:
        """Record a heartbeat now."""
        self.last = time.monotonic()
        self.report = report

    def alive(self, silence_limit: float) -> bool:
        """Tell whether the last heartbeat is recent enough.

        Args:
            silence_limit (float): Seconds without a heartbeat after which the sender counts as dead.

        Returns:
            bool: True if the last heartbeat is at most silence_limit seconds old.
        """
        return time.monotonic() - self.last <= silence_limit

    def stop(self) -> None:
        """Count the sender as dead until its next beat()."""
        self.last = float("-inf")
