"""Registry: who is sending heartbeats, for any kind of sender.

Layer 1 (common). The Gateway keeps one for the Barrels.
"""

import threading

from services.common.heartbeat.pulse import Pulse


class Registry:
    """The Pulse of every sender seen so far. Thread-safe.

    A sender with no heartbeat for silence_limit seconds counts as dead until its next one.
    """

    def __init__(self, silence_limit: float) -> None:
        """Start empty.

        Args:
            silence_limit (float): Seconds without a heartbeat after which a sender counts as dead.
        """
        self.silence_limit = silence_limit
        self.lock = threading.Lock()
        self.pulses: dict[str, Pulse] = {}

    def beat(self, sender: str, report: dict[str, object] | None = None) -> None:
        """Record a heartbeat: the first one registers the sender, the next ones keep it alive (or bring it back)."""
        with self.lock:
            if sender not in self.pulses:
                self.pulses[sender] = Pulse()
            self.pulses[sender].beat(report)

    def stop(self, sender: str) -> None:
        """Count a sender as dead until its next heartbeat.

        Raises:
            KeyError: The sender never sent a heartbeat.
        """
        with self.lock:
            self.pulses[sender].stop()

    def members(self) -> list[tuple[str, Pulse, bool]]:
        """Return every sender seen so far."""
        with self.lock:
            return [(s, p, p.alive(self.silence_limit)) for s, p in self.pulses.items()]

    def live(self) -> dict[str, Pulse]:
        """Return the senders with a recent heartbeat."""
        return {s: p for s, p, alive in self.members() if alive}
