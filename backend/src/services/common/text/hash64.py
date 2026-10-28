"""hash64: a 64-bit hash of a text that is the same on every machine and in every run.

Layer 1 (common). The Barrels use it to split their URLs into groups and to fingerprint each group, so two Barrels
must get the same number for the same URL: Python's built-in ``hash()`` cannot be used, it changes at every start.
"""

import hashlib


def hash64(text):
    """Return a 64-bit number for a text.

    Args:
        text (str): Any text.

    Returns:
        int: The first 8 bytes of the text's BLAKE2b digest, as an unsigned number (0 to 2**64 - 1).
    """
    digest = hashlib.blake2b(text.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big")
