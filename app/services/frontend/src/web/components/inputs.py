"""Inputs: checks of what the browser sends, done on the server (the only check that counts).

Layer 2 (component). Each function returns the clean value or raises an ApiError with the message to show.
"""

from urllib.parse import parse_qsl, urlencode, urlsplit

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


def clean_query(text: str, max_length: int) -> str:
    """Return a search text: trimmed, not empty, not longer than the Gateway accepts.

    Args:
        text (str): What the user typed.
        max_length (int): Longest query accepted, in characters.

    Raises:
        ApiError: 400 ``empty_query`` or ``query_too_long``.
    """
    query = text.strip()
    if query == "":
        raise ApiError(400, "empty_query", "Escreva o que quer pesquisar.")
    if len(query) > max_length:
        raise ApiError(400, "query_too_long", "A pesquisa é demasiado longa (no máximo %d caracteres)." % max_length)
    return query


def clean_page(text: str, max_page: int) -> int:
    """Return a page number (from 0) from the text of a parameter.

    Args:
        text (str): The parameter: digits only.
        max_page (int): Highest page accepted.

    Raises:
        ApiError: 400 ``invalid_page`` for anything that is not a number from 0 to ``max_page``.
    """
    if not text.isdecimal() or int(text) > max_page:
        raise ApiError(400, "invalid_page", "Número de página inválido.")
    return int(text)


def clean_next(text: str) -> str:
    """Return where to go back to after signing in: a path of this site, or ``/search``.

    Only a path that starts with one ``/`` is accepted (not ``//host``, not a full address), so the sign-in cannot be
    used to send the user to another site.
    """
    if text.startswith("/") and not text.startswith("//") and len(text) <= 2000:
        if "\\" not in text and all(character.isprintable() for character in text):
            return text
    return "/search"


def add_param(path: str, name: str, value: str) -> str:
    """Return a path of this site with one query parameter set (replacing it if it was there)."""
    parts = urlsplit(path)
    pairs = []
    for key, old in parse_qsl(parts.query, keep_blank_values=True):
        if key != name:
            pairs.append((key, old))
    pairs.append((name, value))
    return parts.path + "?" + urlencode(pairs)
