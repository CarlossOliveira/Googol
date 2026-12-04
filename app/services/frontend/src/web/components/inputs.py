"""Inputs: checks of what the browser sends, done on the server (the only check that counts).

Layer 2 (component). Each function returns the clean value or raises an ApiError with the message to show.
"""

from services.common.url.is_safe_url import is_safe_url
from web.types.api_error import ApiError


def clean_url(text: str, max_length: int) -> str:
    """Return a URL to index: trimmed, plain http(s), with no spaces or control characters.

    Args:
        text (str): What the user typed.
        max_length (int): Longest URL accepted, in characters.

    Raises:
        ApiError: 400 ``empty_url`` or ``invalid_url``.
    """
    url = text.strip()
    if url == "":
        raise ApiError(400, "empty_url", "Escreva um URL.")
    if not is_safe_url(url, max_length):
        raise ApiError(400, "invalid_url", "URL inválido: só são aceites endereços http e https, sem espaços.")
    return url
