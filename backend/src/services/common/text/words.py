"""words: how a text is split into words, the same for indexed pages and for search queries.

Layer 1 (common). Using one function on both sides is what makes a query match the pages it should.
"""

import re


def words(text):
    """Split a text into lower-case words, in order.

    A word is a run of letters, digits or ``_`` (accented letters included), so "Carlos-Oliveira" gives
    ["carlos", "oliveira"].

    Args:
        text (str): Any text.

    Returns:
        list[str]: Its words, repeats included.
    """
    return re.findall(r"\w+", text.lower())
