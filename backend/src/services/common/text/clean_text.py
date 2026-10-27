"""clean_text: make a text from outside safe to store and to show.

Layer 1 (common). Used for the titles and snippets of pages (Downloader, and again in the Barrel that stores them).
"""


def clean_text(text, limit):
    """Return a text with every control character turned into a space, whitespace collapsed and a length limit.

    Control characters (ESC of terminal escape sequences, NUL, line breaks...) are what lets a page title rewrite a
    terminal or break a log line. This does NOT escape HTML: the text is plain text, and whoever shows it in a Web
    page must escape it (the Meta 2 templates do, by default).

    Args:
        text (str): Any text, e.g. a page title.
        limit (int): Most characters kept.

    Returns:
        str: The cleaned text, at most limit characters, without leading or trailing spaces.
    """
    kept = []
    for character in text:
        if character.isprintable():
            kept.append(character)
        else:
            kept.append(" ")
    return " ".join("".join(kept).split())[:limit].strip()
