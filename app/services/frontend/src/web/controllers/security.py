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

#: The browser features the site never uses, all switched off (``Permissions-Policy``).
DENIED_FEATURES = (
    "accelerometer", "autoplay", "camera", "display-capture", "fullscreen", "geolocation", "gyroscope",
    "magnetometer", "microphone", "midi", "payment", "publickey-credentials-get", "usb", "xr-spatial-tracking",
)  # fmt: skip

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
            "default-src 'none'",
            "script-src 'self'",
            "style-src 'self'",
            "img-src 'self' data:",
            "font-src 'self'",
            "connect-src 'self'" + websocket,
            "object-src 'none'",
            "frame-src 'none'",
            "worker-src 'none'",
            "manifest-src 'none'",
            "media-src 'none'",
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


def add_security_headers(request: Request, response: Response) -> None:
    """Put the security headers on an answer (every answer, including the 500 the framework builds itself)."""
    headers = response.headers
    headers["Content-Security-Policy"] = policy(request.headers.get("host", ""))
    headers["X-Content-Type-Options"] = "nosniff"
    headers["Referrer-Policy"] = "no-referrer"
    headers["X-Frame-Options"] = "DENY"
    headers["Permissions-Policy"] = ", ".join("%s=()" % feature for feature in DENIED_FEATURES)
    headers["Cross-Origin-Opener-Policy"] = "same-origin"
    headers["Cross-Origin-Embedder-Policy"] = "require-corp"
    headers["Cross-Origin-Resource-Policy"] = "same-origin"
    headers["X-Permitted-Cross-Domain-Policies"] = "none"
    headers["X-DNS-Prefetch-Control"] = "off"
    headers["Origin-Agent-Cluster"] = "?1"
    if request.url.scheme == "https":
        headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
    if request.url.path.startswith(("/api/", "/auth/")):
        headers["Cache-Control"] = "no-store"


def too_large(request: Request, limit: int) -> bool:
    """Tell whether a request declares a body bigger than ``limit`` bytes (or a length that is not a number).

    # ponytail: a chunked body has no declared length and is not limited here; a reverse proxy should cap it.
    """
    declared = request.headers.get("content-length")
    if declared is None:
        return False
    if not declared.isdigit():
        return True
    return int(declared) > limit


def add_security(app: FastAPI, max_body_bytes: int) -> None:
    """Add the security headers, the body size limit and the same-origin check to every HTTP request."""

    @app.middleware("http")
    async def secure(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        """Refuse a cross-site or oversized request; add the headers to every answer."""
        response: Response
        if request.method in CHANGING and not from_this_site(request):
            message = (
                'Pedido recusado: veio de outro sítio ("%s") e só são aceites pedidos feitos pelas páginas deste site.'
                % shorten(request.headers.get("origin", ""))
            )
            response = problem_response(403, "forbidden_origin", message, request.url.path)
        elif too_large(request, max_body_bytes):
            message = "O pedido é maior do que os %d bytes que o site aceita. Envie menos dados." % max_body_bytes
            response = problem_response(413, "payload_too_large", message, request.url.path)
        else:
            response = await call_next(request)
        add_security_headers(request, response)
        return response
