"""LineInput: read a line of text, with the up and down arrows recalling the lines typed before.

Layer 1 (common). Knows nothing about the domain. Each kind of line (an URL, a search...) has its own history, so
the arrows at a prompt only bring back lines typed at that kind of prompt. The history lives in memory and is lost
when the program ends.
"""

try:
    import readline
except ImportError:  # Windows has no readline: its console keeps its own history for input()
    readline = None


class LineInput:
    """Read lines with a history per kind. Not thread-safe: one thread reads.

    Attributes:
        histories (dict[str, list[str]]): The lines typed so far, oldest first, by kind.
    """

    def __init__(self):
        """Start with no history."""
        self.histories = {}

    def ask(self, prompt, kind):
        """Show a prompt and read a line; the up and down arrows walk through the lines of the same kind.

        Args:
            prompt (str): Shown before the input.
            kind (str): Which history to use, e.g. "url" or "search".

        Returns:
            str: The line, as typed.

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
