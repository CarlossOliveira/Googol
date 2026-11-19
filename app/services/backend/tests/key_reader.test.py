"""Tests of KeyReader: arrow keys and plain keys read one at a time from a terminal (a pty stands in for it)."""

import os
import unittest

from services.common.terminal.key_reader import KeyReader


@unittest.skipIf(os.name == "nt", "the pty module does not exist on Windows")
class KeyReaderTest(unittest.TestCase):
    """KeyReader names the key that was pressed."""

    def setUp(self) -> None:
        """Open a pty: what is written to the master end is what the user types."""
        import pty
        import tty

        self.master, self.slave = pty.openpty()
        tty.setcbreak(self.slave)  # so the typed bytes are there before read() looks for them
        self.reader = KeyReader(self.slave)

    def tearDown(self) -> None:
        """Close both ends of the pty."""
        os.close(self.master)
        os.close(self.slave)

    def press(self, data: bytes) -> str:
        """Type some bytes and read the key they make.

        Args:
            data (bytes): What the terminal sends.

        Returns:
            str: The key KeyReader names.
        """
        os.write(self.master, data)
        return self.reader.read()

    def test_arrows(self) -> None:
        """The four arrows, in normal and in application mode."""
        self.assertEqual(self.press(b"\x1b[C"), "right")
        self.assertEqual(self.press(b"\x1b[D"), "left")
        self.assertEqual(self.press(b"\x1b[A"), "up")
        self.assertEqual(self.press(b"\x1b[B"), "down")
        self.assertEqual(self.press(b"\x1bOC"), "right")
        self.assertEqual(self.press(b"\x1bOD"), "left")

    def test_enter_esc_and_characters(self) -> None:
        """Enter, a lone Esc and a plain character."""
        self.assertEqual(self.press(b"\r"), "enter")
        self.assertEqual(self.press(b"\n"), "enter")
        self.assertEqual(self.press(b"\x1b"), "esc")
        self.assertEqual(self.press(b"3"), "3")

    def test_end_of_input_and_unknown_sequences(self) -> None:
        """Ctrl+D is the end of the input; a key sequence that is not an arrow is "other"."""
        self.assertEqual(self.press(b"\x04"), "")
        self.assertEqual(self.press(b"\x1b[3"), "other")

    def test_a_key_does_not_swallow_the_next_one(self) -> None:
        """Keys typed together are read one per call."""
        os.write(self.master, b"\x1b[Cx")
        self.assertEqual(self.reader.read(), "right")
        self.assertEqual(self.reader.read(), "x")

    def test_terminal_is_restored(self) -> None:
        """After a read the terminal settings are the ones it had before."""
        import termios

        before = termios.tcgetattr(self.slave)
        self.press(b"a")
        self.assertEqual(termios.tcgetattr(self.slave), before)

    def test_a_pipe_is_not_interactive(self) -> None:
        """Input from a pipe is read as lines, not as keys."""
        read_end, write_end = os.pipe()
        try:
            self.assertFalse(KeyReader(read_end).is_interactive())
        finally:
            os.close(read_end)
            os.close(write_end)


if __name__ == "__main__":
    unittest.main()
