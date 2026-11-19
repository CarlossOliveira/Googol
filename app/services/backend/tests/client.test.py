"""Tests of Client: the arrow keys in the menu and in the search pages, and the line mode without a terminal."""

import contextlib
import io
import unittest
from collections.abc import Callable
from unittest import mock

import grpc

from services.client.client import Client
from services.common.terminal.key_reader import KeyReader


class FakeKeys(KeyReader):
    """Keys that come from a list, in place of the terminal.

    Attributes:
        presses (list[str]): The keys still to be read.
        interactive (bool): What is_interactive() answers.
    """

    def __init__(self, presses: list[str], interactive: bool = True) -> None:
        """Keep the keys.

        Args:
            presses (list[str]): The keys, as KeyReader.read names them.
            interactive (bool): True for a terminal, False for input from a pipe.
        """
        self.presses = list(presses)
        self.interactive = interactive

    def is_interactive(self) -> bool:
        """Tell if this is a terminal.

        Returns:
            bool: What the test chose.
        """
        return self.interactive

    def read(self) -> str:
        """Give the next key.

        Returns:
            str: The key.

        Raises:
            KeyboardInterrupt: The next key is "ctrl+c", as KeyReader.read does when Ctrl+C is pressed.
        """
        press = self.presses.pop(0)
        if press == "ctrl+c":
            raise KeyboardInterrupt
        return press


def no_gateways() -> list[str]:
    """Return no Gateways: these tests never call one.

    Returns:
        list[str]: Empty.
    """
    return []


def make_client(presses: list[str], interactive: bool = True) -> Client:
    """Build a Client that reads the given keys.

    Args:
        presses (list[str]): The keys it will read.
        interactive (bool): True for a terminal, False for input from a pipe.

    Returns:
        Client: The client.
    """
    return Client(no_gateways, 1, FakeKeys(presses, interactive))


def quietly(function: Callable[..., object], *args: object) -> object:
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

    def test_right_arrow_goes_forward(self) -> None:
        """Two steps right from the first option (1) reach the third (3)."""
        client = make_client(["right", "right", "enter"])
        self.assertEqual(quietly(client._menu_choice), "3")

    def test_left_arrow_goes_back_and_wraps_around(self) -> None:
        """Left from the first option wraps to the last one (0, Sair)."""
        client = make_client(["left", "enter"])
        self.assertEqual(quietly(client._menu_choice), "0")

    def test_enter_picks_the_first_option(self) -> None:
        """With no arrow, Enter picks the highlighted first option."""
        client = make_client(["enter"])
        self.assertEqual(quietly(client._menu_choice), "1")

    def test_typing_a_number_still_works(self) -> None:
        """The old way, the option's number, picks it at once; other keys are ignored."""
        client = make_client(["x", "right", "2"])
        self.assertEqual(quietly(client._menu_choice), "2")

    def test_end_of_input_leaves(self) -> None:
        """Ctrl+D ends the menu."""
        client = make_client([""])
        self.assertIsNone(quietly(client._menu_choice))

    def test_ctrl_c_at_the_menu_leaves(self) -> None:
        """Ctrl+C at the menu ends run() cleanly, with no traceback."""
        client = make_client(["right", "ctrl+c"])
        quietly(client.run)

    def test_ctrl_c_inside_an_option_goes_back_to_the_menu(self) -> None:
        """Ctrl+C while an option runs comes back to the menu, which then still answers (here: 0 leaves)."""
        client = make_client(["enter", "0"])
        with mock.patch.object(client, "index_url", side_effect=KeyboardInterrupt):
            quietly(client.run)
        keys = client.keys
        assert isinstance(keys, FakeKeys)
        self.assertEqual(keys.presses, [])

    def test_a_recovering_system_is_explained(self) -> None:
        """The Gateway's 'system recovering' refusal is shown as a plain message, not as an error code."""

        class Recovering(grpc.RpcError):
            """A refusal like the one a Gateway sends while its Barrels catch up."""

            def code(self) -> grpc.StatusCode:
                """Return the status.

                Returns:
                    grpc.StatusCode: UNAVAILABLE.
                """
                return grpc.StatusCode.UNAVAILABLE

            def details(self) -> str:
                """Return the message.

                Returns:
                    str: What Gateway.RECOVERING says.
                """
                return "system recovering: the barrels are catching up with each other, try again in a moment"

        client = make_client([])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            client._show_error(Recovering())
        self.assertIn("recuperar", output.getvalue())
        self.assertNotIn("UNAVAILABLE", output.getvalue())

    def test_without_a_terminal_a_line_is_read(self) -> None:
        """Input from a pipe lists the menu and reads a whole line."""
        client = make_client([], interactive=False)
        with mock.patch("builtins.input", return_value=" 4 "):
            self.assertEqual(quietly(client._menu_choice), "4")

    def test_without_a_terminal_end_of_input_leaves(self) -> None:
        """Input from a pipe that ends gives None."""
        client = make_client([], interactive=False)
        with mock.patch("builtins.input", side_effect=EOFError):
            self.assertIsNone(quietly(client._menu_choice))


class PageTest(unittest.TestCase):
    """In the pages of a search the right arrow is next, the left arrow is previous, Enter goes back."""

    def test_right_arrow_is_next_page(self) -> None:
        """Right goes to the next page when there may be one."""
        client = make_client(["right"])
        self.assertEqual(quietly(client._page_choice, True, False), "next")

    def test_left_arrow_is_previous_page(self) -> None:
        """Left goes to the previous page when there is one."""
        client = make_client(["left"])
        self.assertEqual(quietly(client._page_choice, True, True), "previous")

    def test_arrows_without_a_page_there_are_ignored(self) -> None:
        """Right on the last page and left on the first page do nothing; Enter still goes back."""
        client = make_client(["right", "left", "x", "enter"])
        self.assertEqual(quietly(client._page_choice, False, False), "back")
        keys = client.keys
        assert isinstance(keys, FakeKeys)
        self.assertEqual(keys.presses, [])

    def test_esc_goes_back(self) -> None:
        """Esc goes back to the menu like Enter."""
        client = make_client(["esc"])
        self.assertEqual(quietly(client._page_choice, True, True), "back")

    def test_without_a_terminal_s_and_a_are_used(self) -> None:
        """Input from a pipe keeps s (next) and a (previous); the other lines go back."""
        client = make_client([], interactive=False)
        for typed, wanted in (("s", "next"), ("a", "previous"), ("", "back"), ("x", "back")):
            with mock.patch("builtins.input", return_value=typed):
                self.assertEqual(quietly(client._page_choice, True, True), wanted, typed)

    def test_without_a_terminal_s_needs_a_next_page(self) -> None:
        """Typing "s" on the last page, or "a" on the first, goes back to the menu."""
        client = make_client([], interactive=False)
        with mock.patch("builtins.input", return_value="s"):
            self.assertEqual(quietly(client._page_choice, False, True), "back")
        with mock.patch("builtins.input", return_value="a"):
            self.assertEqual(quietly(client._page_choice, True, False), "back")


if __name__ == "__main__":
    unittest.main()
