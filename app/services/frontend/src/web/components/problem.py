"""Problem answers (RFC 9457) and the ``Link`` header of paged answers (RFC 8288): the only place that builds them.

Layer 2 (component). Controllers return the resource as it is and raise ``ApiError`` on a failure; the application's
handlers call ``problem_response``.
"""

from http import HTTPStatus
from urllib.parse import urlencode

from fastapi.responses import JSONResponse

from web.types.problem import Problem

#: The media type of an error answer.
PROBLEM_JSON = "application/problem+json"

#: Where the identifiers of the kinds of error live. They are names: nothing needs to be served there.
PROBLEM_TYPES = "/problems/"


def problem(status: int, code: str, detail: str, instance: str) -> Problem:
    """Build the body of an error answer.

    Args:
        status (int): The HTTP status; its standard phrase is the ``title``.
        code (str): The kind of error, such as ``query_too_long``; it becomes the path ``/problems/query-too-long``.
        detail (str): The sentence for the user: what happened, with the value and the limit, and what to do.
        instance (str): The path of the request that failed.
    """
    title = "Error"
    try:
        title = HTTPStatus(status).phrase
    except ValueError:
        pass
    return {
        "type": PROBLEM_TYPES + code.replace("_", "-"),
        "title": title,
        "status": status,
        "detail": detail,
        "instance": instance,
    }


def problem_response(
    status: int, code: str, detail: str, instance: str, headers: dict[str, str] | None = None
) -> JSONResponse:
    """Build the whole error answer: the status, ``application/problem+json`` and the extra headers (``Allow``…)."""
    return JSONResponse(
        problem(status, code, detail, instance), status_code=status, media_type=PROBLEM_JSON, headers=headers
    )


def page_links(path: str, params: dict[str, str], page: int, has_previous: bool, has_next: bool) -> str:
    """Return the value of the ``Link`` header of a page: the previous and the next one, or "" if there is neither.

    Args:
        path (str): The path of the collection, such as ``/api/search``.
        params (dict[str, str]): The query parameters other than the page number.
        page (int): The number of this page, from 0.
        has_previous (bool): Whether there is a page before this one.
        has_next (bool): Whether there is a page after this one.
    """
    links = []
    if has_previous:
        query = urlencode({**params, "page": str(page - 1)})
        links.append('<%s?%s>; rel="prev"' % (path, query))
    if has_next:
        query = urlencode({**params, "page": str(page + 1)})
        links.append('<%s?%s>; rel="next"' % (path, query))
    return ", ".join(links)
