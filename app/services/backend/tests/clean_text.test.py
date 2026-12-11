"""Tests of clean_text: titles and snippets from outside become safe plain text."""

import unittest

from services.common.text.clean_text import clean_text


class CleanTextTest(unittest.TestCase):
    """clean_text removes control characters, collapses spaces and cuts to a limit."""

    def test_control_characters_become_spaces(self) -> None:
        """ESC (terminal escapes), NUL and line breaks never survive."""
        cleaned = clean_text("a\x1b[31mb\x00c\nd\re", 100)
        for character in cleaned:
            self.assertTrue(character.isprintable(), repr(character))
        self.assertNotIn("\x1b", cleaned)

    def test_whitespace_is_collapsed_and_trimmed(self) -> None:
        """Runs of spaces, tabs and newlines become one space; the ends are trimmed."""
        self.assertEqual(clean_text("  a   b\n\tc  ", 100), "a b c")

    def test_limit_cuts_the_text(self) -> None:
        """No more than limit characters are kept, and the cut never leaves a trailing space."""
        self.assertEqual(clean_text("abcdef", 3), "abc")
        self.assertEqual(clean_text("ab  cd", 3), "ab")

    def test_html_is_not_escaped(self) -> None:
        """Text is stored as plain text: escaping is done on output, not on input."""
        self.assertEqual(clean_text("<b>x</b> & y", 100), "<b>x</b> & y")

    def test_empty_text(self) -> None:
        """An empty or blank text gives an empty text."""
        self.assertEqual(clean_text("", 10), "")
        self.assertEqual(clean_text(" \n\t ", 10), "")

    def test_composed_form(self) -> None:
        """The same text written with a combining accent is stored in the composed form."""
        self.assertEqual(clean_text("cafe\u0301", 20), "caf\u00e9")


if __name__ == "__main__":
    unittest.main()
