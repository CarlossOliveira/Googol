"""Tests of Backoff: the exponential pause of the workers while a barrel does not answer."""

import unittest

from services.common.flow.backoff import Backoff


class BackoffTest(unittest.TestCase):
    """Backoff pauses 1 s, 2 s, 4 s ... up to a maximum, and ends at the first success."""

    def test_no_pause_at_first(self) -> None:
        """A new Backoff is not paused."""
        backoff = Backoff(30)
        self.assertTrue(backoff.over())
        self.assertEqual(backoff.wait, 0)

    def test_first_failure_pauses_one_second(self) -> None:
        """The first failure starts a pause of 1 s."""
        backoff = Backoff(30)
        backoff.fail()
        self.assertEqual(backoff.wait, 1)
        self.assertFalse(backoff.over())

    def test_failures_during_the_pause_do_not_lengthen_it(self) -> None:
        """Tries that started before the pause ended do not double it again."""
        backoff = Backoff(30)
        backoff.fail()
        backoff.fail()
        backoff.fail()
        self.assertEqual(backoff.wait, 1)

    def test_pause_doubles_up_to_the_maximum(self) -> None:
        """Each failure after a pause doubles it, never past the maximum."""
        backoff = Backoff(5)
        seen = []
        for _ in range(5):
            backoff.retry_at = 0.0  # the pause has run out
            backoff.fail()
            seen.append(backoff.wait)
        self.assertEqual(seen, [1, 2, 4, 5, 5])

    def test_ok_ends_the_pause(self) -> None:
        """A success ends the pause and says there was one."""
        backoff = Backoff(30)
        backoff.fail()
        self.assertTrue(backoff.ok())
        self.assertTrue(backoff.over())
        self.assertEqual(backoff.wait, 0)

    def test_ok_without_a_pause(self) -> None:
        """A success when nothing was paused says so."""
        self.assertFalse(Backoff(30).ok())

    def test_pause_restarts_at_one_second_after_ok(self) -> None:
        """After a success the next failure pauses 1 s again."""
        backoff = Backoff(30)
        backoff.fail()
        backoff.retry_at = 0.0
        backoff.fail()
        backoff.ok()
        backoff.fail()
        self.assertEqual(backoff.wait, 1)


if __name__ == "__main__":
    unittest.main()
