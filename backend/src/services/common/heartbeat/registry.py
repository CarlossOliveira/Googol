"""Registry: who is sending heartbeats, for any kind of sender."""

import threading

from services.common.heartbeat.pulse import Pulse


class Registry:
    """The Pulse of every sender seen so far (Downloaders, Barrels), thread-safe. A sender with no heartbeat for
    silence_limit seconds counts as dead until its next one."""

    def __init__(self, silence_limit):
        self.silence_limit = silence_limit
        self.lock = threading.Lock()
        self.pulses = {}  # sender -> Pulse

    def beat(self, sender, report=None):
        """A heartbeat: the first one registers the sender, the next ones keep it alive (or bring it back)."""
        with self.lock:
            if sender not in self.pulses:
                self.pulses[sender] = Pulse()
            self.pulses[sender].beat(report)

    def stop(self, sender):
        """Count as dead until its next heartbeat."""
        with self.lock:
            self.pulses[sender].stop()

    def members(self):
        """Every sender as (sender, pulse, alive)."""
        with self.lock:
            return [(s, p, p.alive(self.silence_limit)) for s, p in self.pulses.items()]

    def live(self):
        """{sender: pulse} of the ones with a recent heartbeat."""
        return {s: p for s, p, alive in self.members() if alive}
