"""Tests of Consistency: the system is recovering only when two checks in a row find the barrels different."""

import time
import unittest

from services.gateway.components.consistency import Consistency


class Asker:
    """Gives the fingerprints a check would find, and counts the checks.

    Attributes:
        prints (list[list[int]]): What every check finds, one list per barrel.
        asked (int): How many checks were made.
    """

    def __init__(self, prints: list[list[int]]) -> None:
        """Start with what the checks find.

        Args:
            prints (list[list[int]]): The fingerprints of each barrel.
        """
        self.prints = prints
        self.asked = 0

    def __call__(self) -> list[list[int]]:
        """Make one check.

        Returns:
            list[list[int]]: The fingerprints.
        """
        self.asked += 1
        return self.prints


class ConsistencyTest(unittest.TestCase):
    """The grace period, the refusal and the way out of it."""

    def test_equal_barrels_are_not_recovering(self) -> None:
        """The same fingerprints everywhere: nothing to recover."""
        ask = Asker([[1, 2], [1, 2]])
        self.assertFalse(Consistency(0).recovering(ask))

    def test_no_barrel_or_one_barrel_is_not_recovering(self) -> None:
        """With nothing to compare there is nothing to recover."""
        consistency = Consistency(0)
        self.assertFalse(consistency.recovering(Asker([])))
        self.assertFalse(consistency.recovering(Asker([[1, 2]])))

    def test_the_second_difference_in_a_row_is_recovering(self) -> None:
        """One difference is a grace period; a second one in a row is a recovery."""
        consistency = Consistency(0)
        ask = Asker([[1, 2], [1, 3]])
        self.assertFalse(consistency.recovering(ask))
        self.assertTrue(consistency.recovering(ask))
        self.assertTrue(consistency.recovering(ask))

    def test_equal_again_clears_it(self) -> None:
        """A check that finds the barrels equal ends the recovery, and the grace period starts over."""
        consistency = Consistency(0)
        different = Asker([[1, 2], [1, 3]])
        consistency.recovering(different)
        self.assertTrue(consistency.recovering(different))
        self.assertFalse(consistency.recovering(Asker([[1, 2], [1, 2]])))
        self.assertFalse(consistency.recovering(different))

    def test_checks_are_at_least_one_interval_apart(self) -> None:
        """Within the interval the last state is answered, with no new check."""
        consistency = Consistency(60)
        ask = Asker([[1, 2], [1, 3]])
        for _ in range(5):
            consistency.recovering(ask)
        self.assertEqual(ask.asked, 1)

    def test_a_check_is_made_again_after_the_interval(self) -> None:
        """Once the interval is over the barrels are asked again."""
        consistency = Consistency(0.05)
        ask = Asker([[1, 2], [1, 3]])
        self.assertFalse(consistency.recovering(ask))
        time.sleep(0.06)
        self.assertTrue(consistency.recovering(ask))


class InSyncTest(unittest.TestCase):
    """While recovering, only the barrels equal to the largest one are in sync."""

    def test_the_largest_barrel_is_the_reference(self) -> None:
        """The smaller barrel that differs is the one out of sync, whatever the order."""
        consistency = Consistency(0)
        consistency.recovering_now = True
        synced = consistency.in_sync({"a:1": [1], "b:2": [2], "c:3": [2]}, {"a:1": 1, "b:2": 5, "c:3": 5})
        self.assertEqual(synced, {"b:2", "c:3"})

    def test_all_in_sync_when_not_recovering(self) -> None:
        """A single difference (the grace period) marks nobody."""
        consistency = Consistency(0)
        self.assertEqual(consistency.in_sync({"a:1": [1], "b:2": [2]}, {"a:1": 1, "b:2": 5}), {"a:1", "b:2"})


if __name__ == "__main__":
    unittest.main()
