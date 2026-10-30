"""Tests of Client: the arrow keys in the menu and in the search pages, and the line mode without a terminal."""

import contextlib
import io
import unittest
from unittest import mock

from services.client.client import Client
from stubs.proto import googol_pb2


class FakeKeys:
    """Keys that come from a list, in place of the terminal.

    Attributes:
        presses (list[str]): The keys still to be read.
        interactive (bool): What is_interactive() answers.
    """

    def __init__(self, presses, interactive=True):
        """Keep the keys.

        Args:
            presses (list[str]): The keys, as KeyReader.read names them.
            interactive (bool): True for a terminal, False for input from a pipe.
        """
        self.presses = list(presses)
        self.interactive = interactive

    def is_interactive(self):
        """Tell if this is a terminal.

        Returns:
            bool: What the test chose.
        """
        return self.interactive

    def read(self):
        """Give the next key.

        Returns:
            str: The key.
        """
        return self.presses.pop(0)


def no_gateways():
    """Return no Gateways: these tests never call one.

    Returns:
        list[str]: Empty.
    """
    return []


def make_client(presses, interactive=True):
    """Build a Client that reads the given keys.

    Args:
        presses (list[str]): The keys it will read.
        interactive (bool): True for a terminal, False for input from a pipe.

    Returns:
        Client: The client.
    """
    return Client(no_gateways, 1, FakeKeys(presses, interactive))


def quietly(function, *args):
    """Call a function with what it prints thrown away.

    Args:
        function (Callable[..., object]): What to call.
        *args (object): Its arguments.

    Returns:
        object: What it returns.
    """
    with contextlib.redirect_stdout(io.StringIO()):
        return function(*args)


class MenuTest(unittest.TestCase):
    """In a terminal the arrows move the highlighted option and Enter picks it."""

    def test_right_arrow_goes_forward(self):
        """Two steps right from the first option (1) reach the third (3)."""
        client = make_client(["right", "right", "enter"])
        self.assertEqual(quietly(client._menu_choice), "3")

    def test_left_arrow_goes_back_and_wraps_around(self):
        """Left from the first option wraps to the last one (0, Sair)."""
        client = make_client(["left", "enter"])
        self.assertEqual(quietly(client._menu_choice), "0")

    def test_enter_picks_the_first_option(self):
        """With no arrow, Enter picks the highlighted first option."""
        client = make_client(["enter"])
        self.assertEqual(quietly(client._menu_choice), "1")

    def test_typing_a_number_still_works(self):
        """The old way, the option's number, picks it at once; other keys are ignored."""
        client = make_client(["x", "right", "2"])
        self.assertEqual(quietly(client._menu_choice), "2")

    def test_end_of_input_leaves(self):
        """Ctrl+D ends the menu."""
        client = make_client([""])
        self.assertIsNone(quietly(client._menu_choice))

    def test_without_a_terminal_a_line_is_read(self):
        """Input from a pipe lists the menu and reads a whole line."""
        client = make_client([], interactive=False)
        with mock.patch("builtins.input", return_value=" 4 "):
            self.assertEqual(quietly(client._menu_choice), "4")

    def test_without_a_terminal_end_of_input_leaves(self):
        """Input from a pipe that ends gives None."""
        client = make_client([], interactive=False)
        with mock.patch("builtins.input", side_effect=EOFError):
            self.assertIsNone(quietly(client._menu_choice))


class PageTest(unittest.TestCase):
    """In the pages of a search the right arrow is next, the left arrow is previous, Enter goes back."""

    def test_right_arrow_is_next_page(self):
        """Right goes to the next page when there may be one."""
        client = make_client(["right"])
        self.assertEqual(quietly(client._page_choice, True, False), "next")

    def test_left_arrow_is_previous_page(self):
        """Left goes to the previous page when there is one."""
        client = make_client(["left"])
        self.assertEqual(quietly(client._page_choice, True, True), "previous")

    def test_arrows_without_a_page_there_are_ignored(self):
        """Right on the last page and left on the first page do nothing; Enter still goes back."""
        client = make_client(["right", "left", "x", "enter"])
        self.assertEqual(quietly(client._page_choice, False, False), "back")
        self.assertEqual(client.keys.presses, [])

    def test_esc_goes_back(self):
        """Esc goes back to the menu like Enter."""
        client = make_client(["esc"])
        self.assertEqual(quietly(client._page_choice, True, True), "back")

    def test_without_a_terminal_s_and_a_are_used(self):
        """Input from a pipe keeps s (next) and a (previous); the other lines go back."""
        client = make_client([], interactive=False)
        for typed, wanted in (("s", "next"), ("a", "previous"), ("", "back"), ("x", "back")):
            with mock.patch("builtins.input", return_value=typed):
                self.assertEqual(quietly(client._page_choice, True, True), wanted, typed)

    def test_without_a_terminal_s_needs_a_next_page(self):
        """Typing "s" on the last page, or "a" on the first, goes back to the menu."""
        client = make_client([], interactive=False)
        with mock.patch("builtins.input", return_value="s"):
            self.assertEqual(quietly(client._page_choice, False, True), "back")
        with mock.patch("builtins.input", return_value="a"):
            self.assertEqual(quietly(client._page_choice, True, False), "back")


if __name__ == "__main__":
    unittest.main()
