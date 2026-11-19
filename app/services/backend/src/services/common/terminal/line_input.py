"""LineInput: read a line of text, with the up and down arrows recalling the lines typed before.

Layer 1 (common). Knows nothing about the domain. Each kind of line (an URL, a search...) has its own history, so
the arrows at a prompt only bring back lines typed at that kind of prompt. The history lives in memory and is lost
when the program ends.
"""

from importlib import import_module
from types import ModuleType

readline: ModuleType | None
try:
    readline = import_module("readline")
except ImportError:  # Windows has no readline: its console keeps its own history for input()
    readline = None


class LineInput:
    """Read lines with a history per kind. Not thread-safe: one thread reads."""

    def __init__(self) -> None:
        """Start with no history."""
        self.histories: dict[str, list[str]] = {}

    def ask(self, prompt: str, kind: str) -> str:
        """Show a prompt and read a line; the up and down arrows walk through the lines of the same kind.

        Raises:
            EOFError: The input ended (Ctrl+D).
        """
        lines = self.histories.setdefault(kind, [])
        if readline is not None:
            readline.clear_history()
            for line in lines:
                readline.add_history(line)
        typed = input(prompt)
        remembered = typed.strip()
        # ponytail: unbounded, it only grows with what one person types in one session.
        if remembered != "" and (len(lines) == 0 or lines[-1] != remembered):
            lines.append(remembered)
        return typed
