"""Tests of LineInput: the lines typed before come back with the up and down arrows, one history per kind."""

import unittest
from unittest import mock

from services.common.terminal import line_input
from services.common.terminal.line_input import LineInput


def history_now() -> list[str]:
    """Return what the up arrow would walk through right now (oldest first).

    Returns:
        list[str]: The lines in the readline history.
    """
    readline = line_input.readline
    assert readline is not None  # these tests run only where readline exists
    items = []
    for number in range(1, readline.get_current_history_length() + 1):
        items.append(readline.get_history_item(number))
    return items


class LineInputTest(unittest.TestCase):
    """LineInput remembers the lines of each kind and gives them back at the next prompt of that kind."""

    def type_lines(self, lines_input: LineInput, kind: str, typed: str) -> list[str]:
        """Answer one prompt and note the history that was available while it was open.

        Args:
            lines_input (LineInput): The reader.
            kind (str): The kind of line.
            typed (str): What the user types.

        Returns:
            list[str]: The history the user could walk through at that prompt.
        """
        seen = []

        def answer(prompt: str) -> str:
            """Stand in for input(): note the history and answer.

            Args:
                prompt (str): The prompt (ignored).

            Returns:
                str: The line the user types.
            """
            if line_input.readline is not None:
                seen.extend(history_now())
            return typed

        with mock.patch("builtins.input", answer):
            lines_input.ask("> ", kind)
        return seen

    def test_the_line_is_returned_as_typed(self) -> None:
        """The caller gets the text unchanged; stripping is its business."""
        with mock.patch("builtins.input", return_value="  hello "):
            self.assertEqual(LineInput().ask("> ", "search"), "  hello ")

    def test_lines_are_remembered_in_order(self) -> None:
        """Each line typed is kept, oldest first."""
        lines_input = LineInput()
        for typed in ("one", "two", "three"):
            self.type_lines(lines_input, "search", typed)
        self.assertEqual(lines_input.histories["search"], ["one", "two", "three"])

    def test_empty_and_repeated_lines_are_not_kept(self) -> None:
        """An empty line and the same line twice in a row are not added again."""
        lines_input = LineInput()
        for typed in ("one", "one", "  ", "", "two", "one"):
            self.type_lines(lines_input, "url", typed)
        self.assertEqual(lines_input.histories["url"], ["one", "two", "one"])

    def test_each_kind_has_its_own_history(self) -> None:
        """What was typed as a search is not offered at the URL prompt."""
        lines_input = LineInput()
        self.type_lines(lines_input, "search", "universidade")
        self.type_lines(lines_input, "url", "https://www.uc.pt")
        self.assertEqual(lines_input.histories["search"], ["universidade"])
        self.assertEqual(lines_input.histories["url"], ["https://www.uc.pt"])

    @unittest.skipIf(line_input.readline is None, "no readline on this system")
    def test_the_arrows_walk_through_the_lines_of_that_kind(self) -> None:
        """At a prompt, the readline history holds exactly the earlier lines of its kind."""
        lines_input = LineInput()
        self.type_lines(lines_input, "search", "universidade")
        self.type_lines(lines_input, "url", "https://www.uc.pt")
        self.type_lines(lines_input, "search", "coimbra")
        self.assertEqual(self.type_lines(lines_input, "search", "x"), ["universidade", "coimbra"])
        self.assertEqual(self.type_lines(lines_input, "url", "y"), ["https://www.uc.pt"])
        self.assertEqual(self.type_lines(lines_input, "page", "z"), [])

    def test_end_of_input_is_passed_on(self) -> None:
        """Ctrl+D raises EOFError for the caller and adds nothing."""
        lines_input = LineInput()
        with mock.patch("builtins.input", side_effect=EOFError):
            with self.assertRaises(EOFError):
                lines_input.ask("> ", "url")
        self.assertEqual(lines_input.histories["url"], [])


if __name__ == "__main__":
    unittest.main()
