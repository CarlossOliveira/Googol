"""Tests of BarrelInfo: the per-Barrel average answer time of the stats (in deciseconds)."""

import unittest


from services.gateway.components.barrel_info import BarrelInfo


class BarrelInfoTest(unittest.TestCase):
    """BarrelInfo averages the answer times it is told about."""

    def test_no_answers_yet(self):
        """Before the first answer the average is 0."""
        self.assertEqual(BarrelInfo(stub=None).average_ds(), 0.0)

    def test_average_in_deciseconds(self):
        """0.1 s and 0.3 s average 0.2 s, which is 2 deciseconds."""
        info = BarrelInfo(stub=None)
        info.record(0.1)
        info.record(0.3)
        self.assertEqual(info.calls, 2)
        self.assertAlmostEqual(info.average_ds(), 2.0)


if __name__ == "__main__":
    unittest.main()
