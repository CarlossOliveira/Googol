"""KeyReader: read one key press from the terminal, arrow keys included.

Layer 1 (common). Knows nothing about the domain. The client uses it for the menu and for the pages of a search; text
the user types is still read with ``input``. Works on Linux and macOS (``termios``) and on Windows (``msvcrt``).
"""

import os
import sys

#: What a Unix terminal sends after ESC for each arrow key (normal mode and application mode).
UNIX_ARROWS = {
    "[A": "up",
    "[B": "down",
    "[C": "right",
    "[D": "left",
    "OA": "up",
    "OB": "down",
    "OC": "right",
    "OD": "left",
}
#: What the Windows console sends after a 0x00 or 0xE0 prefix for each arrow key.
WINDOWS_ARROWS = {"H": "up", "P": "down", "M": "right", "K": "left"}
#: Seconds to wait after ESC for the rest of an arrow sequence when the caller does not say (``ESCAPE_WAIT``).
ESCAPE_WAIT = 0.05


class KeyReader:
    """Read single key presses, without waiting for Enter. Not thread-safe: one thread reads."""

    def __init__(self, fd: int = 0, escape_wait: float = ESCAPE_WAIT) -> None:
        """Remember where keys are read from.

        Args:
            escape_wait (float): Seconds to wait after ESC for the rest of an arrow sequence.
        """
        self.fd = fd
        self.escape_wait = escape_wait

    def is_interactive(self) -> bool:
        """Tell if keys can be read one by one: the input and the output are both a terminal.

        Returns:
            bool: False when the input or the output is a pipe or a file (then the caller reads whole lines).
        """
        return os.isatty(self.fd) and sys.stdout.isatty()

    def read(self) -> str:
        """Wait for one key press and name it.

        Ctrl+C still raises KeyboardInterrupt.

        Returns:
            str: "up", "down", "left", "right", "enter", "esc", "other" (an unknown key sequence), "" at the end of
            the input (Ctrl+D, Ctrl+Z), or the character typed.

        Raises:
            KeyboardInterrupt: Ctrl+C was pressed.
        """
        if os.name == "nt":
            return self._read_windows()
        return self._read_unix()

    def _read_unix(self) -> str:
        """Read one key with the terminal in cbreak mode (no line wait, no echo, Ctrl+C still works).

        The terminal settings are put back before returning.
        """
        import termios
        import tty

        saved = termios.tcgetattr(self.fd)
        try:
            tty.setcbreak(self.fd, termios.TCSADRAIN)  # the default flushes keys typed ahead
            data = os.read(self.fd, 1)
            if data == b"":
                return ""
            if data == b"\x1b":
                return self._read_escape()
            return self._name(data.decode("utf-8", "replace"))
        finally:
            termios.tcsetattr(self.fd, termios.TCSADRAIN, saved)

    def _read_escape(self) -> str:
        """Read what follows an ESC: the rest of an arrow sequence, or nothing if the user pressed Esc."""
        import select

        ready, _, _ = select.select([self.fd], [], [], self.escape_wait)
        if len(ready) == 0:
            return "esc"
        sequence = os.read(self.fd, 2).decode("ascii", "replace")
        return UNIX_ARROWS.get(sequence, "other")

    def _read_windows(self) -> str:
        """Read one key from the Windows console.

        Raises:
            KeyboardInterrupt: Ctrl+C was pressed (``msvcrt`` hands it over as a character).
        """
        import msvcrt

        char = msvcrt.getwch()  # type: ignore[attr-defined]  # Windows only
        if char in ("\x00", "\xe0"):
            return WINDOWS_ARROWS.get(msvcrt.getwch(), "other")  # type: ignore[attr-defined]  # Windows only
        if char == "\x03":
            raise KeyboardInterrupt
        return self._name(char)

    def _name(self, char: str) -> str:
        """Give a name to the keys that are not plain characters."""
        if char in ("\r", "\n"):
            return "enter"
        if char == "\x1b":
            return "esc"
        if char in ("\x04", "\x1a"):
            return ""
        return char
