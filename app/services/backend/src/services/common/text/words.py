"""words: how a text is split into words, the same for indexed pages and for search queries.

Layer 1 (common). Using one function on both sides is what makes a query match the pages it should.
"""

import re
import unicodedata


def words(text: str) -> list[str]:
    """Split a text into lower-case words, in order.

    A word is a run of letters, digits or ``_`` (accented letters included), so "Carlos-Oliveira" gives
    ["carlos", "oliveira"]. The text is first put in the composed form (NFC), so "é" written as "e" plus an accent
    is the same word as the single character "é": otherwise the accent would be dropped (it is not a word character) and the
    page and the query would not match.
    """
    return re.findall(r"\w+", unicodedata.normalize("NFC", text).lower())
