"""Tests of words: the one way pages and queries are split into words."""

import unittest

from services.common.text.words import words


class WordsTest(unittest.TestCase):
    """words lower-cases and splits on anything that is not a letter, digit or underscore."""

    def test_lower_case_and_order(self) -> None:
        """Words come in lower case, in the order of the text."""
        self.assertEqual(words("Universidade de Coimbra"), ["universidade", "de", "coimbra"])

    def test_punctuation_splits_words(self) -> None:
        """Hyphens and punctuation separate words."""
        self.assertEqual(words("Carlos-Oliveira, Portugal!"), ["carlos", "oliveira", "portugal"])

    def test_repeats_are_kept(self) -> None:
        """Repeated words stay repeated."""
        self.assertEqual(words("a b a"), ["a", "b", "a"])

    def test_accents_digits_and_underscore(self) -> None:
        """Accented letters, digits and ``_`` belong to words."""
        self.assertEqual(words("Informática 2026 foo_bar"), ["informática", "2026", "foo_bar"])

    def test_nothing_to_split(self) -> None:
        """No words at all gives an empty list."""
        self.assertEqual(words(""), [])
        self.assertEqual(words(" ,.; "), [])

    def test_page_and_query_agree(self) -> None:
        """A query splits exactly like the page text it should match."""
        page = words("A Universidade de Coimbra, fundada em 1290.")
        query = words("UNIVERSIDADE  de coimbra")
        self.assertEqual(page[1:4], query)

    def test_accent_written_in_two_ways_is_one_word(self) -> None:
        """One accented letter, as one character or as a letter plus a combining accent, is one word (NFC)."""
        self.assertEqual(words("cafe\u0301"), words("caf\u00e9"))
        self.assertEqual(words("cafe\u0301"), ["caf\u00e9"])


if __name__ == "__main__":
    unittest.main()
