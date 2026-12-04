"""create_app: builds the FastAPI application and wires the controllers to the pieces they use.

Layer 3 (wiring): no logic of its own beyond the error pages and the shared objects.
"""

import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

from services.common.config.config import Config
from web.controllers.health import health_router
from web.types.settings import Settings

log = logging.getLogger(__name__)

#: The templates (the views) and the static files, next to this module.
VIEWS = Path(__file__).parent / "views"
STATIC = Path(__file__).parent / "static"

#: The title and message of the error pages, by status. Other statuses use the last one.
ERROR_TEXTS = {
    400: ("Pedido inválido", "O pedido tem dados que o site não aceita."),
    404: ("Página não encontrada", "Esta página não existe."),
    405: ("Método não permitido", "Esta página não aceita esse tipo de pedido."),
    500: ("Erro no servidor", "Algo correu mal. Tente outra vez daqui a pouco."),
}


def create_app(config: Config) -> FastAPI:
    """Build the Web application.

    Args:
        config (Config): The configuration; the Gateways are read from it at every request.

    Raises:
        KeyError: A setting is missing from the file.
    """
    settings = Settings.from_config(config)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)  # no API documentation pages
    templates = Jinja2Templates(directory=VIEWS)
    app.state.settings = settings
    app.state.templates = templates
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    app.include_router(health_router())

    def error_page(request: Request, status: int) -> HTMLResponse:
        """Render the error page of a status, with no technical detail."""
        title, message = ERROR_TEXTS.get(status, ERROR_TEXTS[500])
        context = {"status": status, "title": title, "message": message, "active": ""}
        return templates.TemplateResponse(request, "error.html", context, status_code=status)

    @app.exception_handler(StarletteHTTPException)
    def http_error(request: Request, error: StarletteHTTPException) -> Response:
        """Show the site's own page for 404, 405 and the rest."""
        return error_page(request, error.status_code)

    @app.exception_handler(RequestValidationError)
    def invalid_request(request: Request, error: RequestValidationError) -> Response:
        """Answer 400 (not 422) for a request whose parameters are not valid."""
        return error_page(request, 400)

    @app.exception_handler(Exception)
    def unexpected(request: Request, error: Exception) -> Response:
        """Log a bug and show a page without the traceback."""
        log.error("unhandled error", exc_info=error, extra={"path": request.url.path})
        return error_page(request, 500)

    return app
