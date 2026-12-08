"""Security controller: the security headers of every answer and a same-origin check for requests that change something.

Layer 3 (controller). The pages load only their own files (no inline script or style), so the content security policy
can forbid everything else.
"""

import re
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response

from web.components.inputs import shorten
from web.components.problem import problem_response

#: What a ``Host`` header may look like before it is put in the policy (a host name or address, maybe with a port).
HOST = re.compile(r"^[A-Za-z0-9.\-:\[\]]{1,255}$")

#: The methods that change something on the server.
CHANGING = ("POST", "PUT", "PATCH", "DELETE")


def policy(host: str) -> str:
    """Return the content security policy for a request to ``host``.

    Everything comes from this site; the WebSocket of the statistics is allowed explicitly for this host (older browsers
    do not count it as ``'self'``). Nothing can frame the site.
    """
    websocket = ""
    if HOST.match(host):
        websocket = " ws://%s wss://%s" % (host, host)
    return "; ".join(
        [
            "default-src 'self'",
            "script-src 'self'",
            "style-src 'self'",
            "img-src 'self' data:",
            "connect-src 'self'" + websocket,
            "base-uri 'none'",
            "form-action 'self'",
            "frame-ancestors 'none'",
        ]
    )


def from_this_site(request: Request) -> bool:
    """Tell whether a request comes from a page of this site.

    A browser always sends ``Origin`` on a request that changes something. A different host there (or ``null``) means
    another site is using the visitor's browser; a client with no ``Origin`` (not a browser) is allowed.
    """
    origin = request.headers.get("origin")
    if origin is None:
        return True
    return urlsplit(origin).netloc == request.headers.get("host")


def add_security(app: FastAPI) -> None:
    """Add the security headers and the same-origin check to every HTTP request of the application."""

    @app.middleware("http")
    async def secure(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        """Refuse a cross-site request that changes something; add the headers to every answer."""
        if request.method in CHANGING and not from_this_site(request):
            message = (
                'Pedido recusado: veio de outro sítio ("%s") e só são aceites pedidos feitos pelas páginas deste site.'
                % shorten(request.headers.get("origin", ""))
            )
            return problem_response(403, "forbidden_origin", message, request.url.path)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = policy(request.headers.get("host", ""))
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if request.url.path.startswith(("/api/", "/auth/")):
            response.headers["Cache-Control"] = "no-store"
        return response
