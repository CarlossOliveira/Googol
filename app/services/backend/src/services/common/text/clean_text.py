"""clean_text: make a text from outside safe to store and to show.

Layer 1 (common). Used for the titles and snippets of pages (Downloader, and again in the Barrel that stores them).
"""

import unicodedata


def clean_text(text: str, limit: int) -> str:
    """Return a text with every control character turned into a space, whitespace collapsed and a length limit.

    Control characters (ESC of terminal escape sequences, NUL, line breaks...) are what lets a page title rewrite a
    terminal or break a log line. This does NOT escape HTML: the text is plain text, and whoever shows it in a Web
    page must escape it (the Meta 2 templates do, by default).

    The text is put in the composed form (NFC) first, so the same word is stored the same way however it was written.

    Returns:
        str: The cleaned text, at most limit characters, without leading or trailing spaces.
    """
    kept = []
    for character in unicodedata.normalize("NFC", text):
        if character.isprintable():
            kept.append(character)
        else:
            kept.append(" ")
    return " ".join("".join(kept).split())[:limit].strip()
