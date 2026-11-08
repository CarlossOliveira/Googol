"""Registry: who is sending heartbeats, for any kind of sender.

Layer 1 (common). The Gateway keeps one for the Barrels.
"""

import threading

from services.common.heartbeat.pulse import Pulse


class Registry:
    """The Pulse of every sender seen so far. Thread-safe.

    A sender with no heartbeat for silence_limit seconds counts as dead until its next one.

    Attributes:
        silence_limit (float): Seconds without a heartbeat after which a sender counts as dead.
        lock (threading.Lock): Guards pulses.
        pulses (dict[object, Pulse]): The Pulse of each sender.
    """

    def __init__(self, silence_limit):
        """Start empty.

        Args:
            silence_limit (float): Seconds without a heartbeat after which a sender counts as dead.
        """
        self.silence_limit = silence_limit
        self.lock = threading.Lock()
        self.pulses = {}

    def beat(self, sender, report=None):
        """Record a heartbeat: the first one registers the sender, the next ones keep it alive (or bring it back).

        Args:
            sender (object): Who sent it, e.g. a host:port.
            report (dict | None): What the sender reported with it.
        """
        with self.lock:
            if sender not in self.pulses:
                self.pulses[sender] = Pulse()
            self.pulses[sender].beat(report)

    def stop(self, sender):
        """Count a sender as dead until its next heartbeat.

        Args:
            sender (object): A sender already registered.

        Raises:
            KeyError: The sender never sent a heartbeat.
        """
        with self.lock:
            self.pulses[sender].stop()

    def members(self):
        """Return every sender seen so far.

        Returns:
            list[tuple[object, Pulse, bool]]: (sender, its Pulse, alive) for each one.
        """
        with self.lock:
            return [(s, p, p.alive(self.silence_limit)) for s, p in self.pulses.items()]

    def live(self):
        """Return the senders with a recent heartbeat.

        Returns:
            dict[object, Pulse]: Each live sender and its Pulse.
        """
        return {s: p for s, p, alive in self.members() if alive}
