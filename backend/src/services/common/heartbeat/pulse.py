"""Pulse: the receiver side of a heartbeat, e.g. the Gateway watching a Barrel.

Layer 1 (common). Kept per sender by a Registry.
"""

import time
from dataclasses import dataclass, field


@dataclass
class Pulse:
    """The last heartbeat seen from one sender.

    Attributes:
        last (float): time.monotonic() of the last heartbeat; -inf after stop().
        report (dict | None): What the sender reported with it, if anything.
    """

    last: float = field(default_factory=time.monotonic)
    report: dict = None

    def beat(self, report=None):
        """Record a heartbeat now.

        Args:
            report (dict | None): What the sender reported with it.
        """
        self.last = time.monotonic()
        self.report = report

    def alive(self, silence_limit):
        """Tell whether the last heartbeat is recent enough.

        Args:
            silence_limit (float): Seconds without a heartbeat after which the sender counts as dead.

        Returns:
            bool: True if the last heartbeat is at most silence_limit seconds old.
        """
        return time.monotonic() - self.last <= silence_limit

    def stop(self):
        """Count the sender as dead until its next beat()."""
        self.last = float("-inf")
