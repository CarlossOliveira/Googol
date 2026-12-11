"""HTTPS redirect: the tiny app that answers every plain-HTTP request with a redirect to the HTTPS site.

Layer 2 (web component). The Web server runs it on its own port when HTTPS is on.
"""

import re

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse, RedirectResponse, Response
from starlette.routing import Route

#: A host name, an IPv4 address or a bracketed IPv6 address. Anything else in ``Host`` is refused.
HOST = re.compile(r"^(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:.]+\])$")


def host_without_port(header: str) -> str:
    """Return the ``Host`` header without its port (``[::1]:80`` gives ``[::1]``)."""
    if header.startswith("["):
        return header[: header.find("]") + 1]
    return header.partition(":")[0]


def create_redirect_app(https_port: int) -> Starlette:
    """Build the app that sends every request to the same path on ``https_port`` (308: the method is kept).

    The host is the one of the ``Host`` header, checked against ``HOST``; anything else is a 400.
    """

    async def redirect(request: Request) -> Response:
        """Answer with the redirect, or 400 if the ``Host`` header is not a plain host name."""
        host = host_without_port(request.headers.get("host", ""))
        if not HOST.match(host):
            return PlainTextResponse("Pedido inválido: o cabeçalho Host não é um nome de máquina.", status_code=400)
        target = "https://%s:%d%s" % (host, https_port, request.url.path)
        if request.url.query:
            target += "?" + request.url.query
        return RedirectResponse(target, status_code=308)

    methods = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    return Starlette(routes=[Route("/{path:path}", redirect, methods=methods)])
