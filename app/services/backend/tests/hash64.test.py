"""Tests of hash64: the same 64-bit number for the same text, on every machine and in every run."""

import unittest

from services.common.text.hash64 import hash64


class Hash64Test(unittest.TestCase):
    """hash64 is stable, 64 bits wide, and different for different texts."""

    def test_known_value(self) -> None:
        """The number of a text never changes (two barrels on two machines must agree on it)."""
        self.assertEqual(hash64("http://a.test/"), 392543177127010321)

    def test_same_text_same_number(self) -> None:
        """Asking twice gives the same number."""
        self.assertEqual(hash64("http://a.test/"), hash64("http://a.test/"))

    def test_fits_in_64_bits(self) -> None:
        """The number is never negative and never needs more than 64 bits (the proto field is a uint64)."""
        for text in ("", "a", "http://a.test/", "ação " * 1000):
            self.assertTrue(0 <= hash64(text) < 2**64)

    def test_different_texts_differ(self) -> None:
        """Two different URLs get different numbers."""
        self.assertNotEqual(hash64("http://a.test/"), hash64("http://b.test/"))


if __name__ == "__main__":
    unittest.main()
