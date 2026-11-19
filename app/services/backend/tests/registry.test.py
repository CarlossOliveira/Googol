"""Tests of Pulse and Registry: heartbeats, how the Gateway knows which Barrels are alive."""

import time
import unittest

from services.common.heartbeat.pulse import Pulse
from services.common.heartbeat.registry import Registry


class PulseTest(unittest.TestCase):
    """A Pulse is alive while its last heartbeat is recent."""

    def test_recent_heartbeat_is_alive(self) -> None:
        """Right after a heartbeat the sender is alive."""
        self.assertTrue(Pulse().alive(60))

    def test_silence_kills(self) -> None:
        """With no heartbeat for longer than the limit the sender is dead."""
        pulse = Pulse()
        time.sleep(0.1)
        self.assertFalse(pulse.alive(0.05))

    def test_beat_brings_it_back_and_stop_kills_it(self) -> None:
        """stop() makes it dead at once; the next beat() revives it and keeps the report."""
        pulse = Pulse()
        pulse.stop()
        self.assertFalse(pulse.alive(60))
        pulse.beat({"size": 3})
        self.assertTrue(pulse.alive(60))
        self.assertEqual(pulse.report, {"size": 3})


class RegistryTest(unittest.TestCase):
    """A Registry tells which of the senders seen so far are alive."""

    def test_first_beat_registers(self) -> None:
        """The first heartbeat of a sender registers it as alive."""
        registry = Registry(60)
        registry.beat("localhost:8000")
        self.assertEqual(list(registry.live()), ["localhost:8000"])

    def test_senders_are_independent(self) -> None:
        """One sender going silent does not affect the others."""
        registry = Registry(60)
        registry.beat("a")
        registry.beat("b")
        registry.stop("a")
        self.assertEqual(list(registry.live()), ["b"])

    def test_silent_sender_is_dead_until_its_next_beat(self) -> None:
        """After silence_limit seconds without a heartbeat the sender is out; a new one brings it back."""
        registry = Registry(0.05)
        registry.beat("a")
        time.sleep(0.1)
        self.assertEqual(registry.live(), {})
        registry.beat("a")
        self.assertEqual(list(registry.live()), ["a"])

    def test_members_reports_dead_ones_too(self) -> None:
        """members() lists every sender seen with its alive flag."""
        registry = Registry(60)
        registry.beat("a")
        registry.beat("b")
        registry.stop("b")
        alive = {sender: flag for sender, _, flag in registry.members()}
        self.assertEqual(alive, {"a": True, "b": False})

    def test_stop_of_unknown_sender(self) -> None:
        """Stopping a sender that never sent a heartbeat raises KeyError."""
        with self.assertRaises(KeyError):
            Registry(60).stop("nobody")

    def test_nobody_registered(self) -> None:
        """With no senders (zero Barrels) nothing is alive and nothing fails."""
        self.assertEqual(Registry(60).live(), {})


if __name__ == "__main__":
    unittest.main()
