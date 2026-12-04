"""create_app: builds the FastAPI application and wires the controllers to the pieces they use.

Layer 3 (wiring): no logic of its own beyond the error answers and the shared objects. The pages are static HTML; the
browser's JavaScript talks to the JSON API under ``/api``.
"""

import logging
from collections.abc import Iterator
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from services.client.components.gateway_client import GatewayClient
from services.common.config.config import Config
from services.common.config.resources import Resources
from web.common.oauth.oauth_client import OAuthClient
from web.common.rest.rest_client import RestClient
from web.common.session.session_store import SessionStore
from web.components.ai_analysis import AiAnalysis
from web.components.gateway_api import GatewayApi
from web.components.github_files import GithubFiles
from web.components.stats_format import views
from web.components.stats_hub import StatsHub
from web.controllers.analysis import analysis_router
from web.controllers.github import github_router
from web.controllers.health import health_router
from web.controllers.indexing import indexing_router
from web.controllers.pages import pages_router
from web.controllers.search import search_router
from web.controllers.security import add_security
from web.controllers.stats import stats_router
from web.types.ai_settings import AiSettings
from web.types.api_error import ApiError
from web.types.github_settings import GithubSettings
from web.types.settings import Settings
from web.types.stats_view import StatsView

log = logging.getLogger(__name__)

#: The static files (HTML pages, CSS, JavaScript), next to this module.
STATIC = Path(__file__).parent / "static"

#: The code and the message of the JSON error answers, by status. Other statuses use the last one.
API_ERRORS = {
    400: ("invalid_request", "O pedido tem dados que o site não aceita."),
    404: ("not_found", "Não existe."),
    405: ("method_not_allowed", "Este endereço não aceita esse tipo de pedido."),
    500: ("server_error", "Algo correu mal. Tente outra vez daqui a pouco."),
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
    resources = Resources(config)

    def gateways() -> list[str]:
        """Return the Gateways to use right now (re-read from the config when it changes)."""
        return resources.every("gateways")

    client = GatewayClient(
        gateways,
        settings.gateway_timeout,
        settings.gateway_rounds,
        settings.gateway_pause_max,
        settings.reconnect_backoff,
    )
    api = GatewayApi(client)

    def stats_stream() -> Iterator[StatsView]:
        """Follow the Gateways' statistics as messages for the browsers."""
        return views(api.watch_stats())

    hub = StatsHub(stats_stream, settings.stats_retry, settings.ws_max_clients)
    github = GithubSettings.from_config(config)
    ai = AiSettings.from_config(config)
    sessions = SessionStore(settings.session_ttl, settings.session_max)
    oauth: OAuthClient | None = None
    if github.enabled:
        oauth = OAuthClient(
            RestClient(github.timeout),
            github.client_id,
            github.client_secret,
            github.authorize_url,
            github.token_url,
            github.redirect_uri,
        )
    files = GithubFiles(RestClient(github.timeout), github)
    analysis = AiAnalysis(RestClient(ai.timeout), ai)
    app.state.settings = settings
    app.state.sessions = sessions
    app.state.config = config
    app.state.api = api
    app.state.hub = hub
    add_security(app)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    app.include_router(health_router())
    app.include_router(pages_router(STATIC))
    app.include_router(indexing_router(api, settings.max_url_length))
    app.include_router(search_router(api, settings))
    app.include_router(stats_router(hub))
    app.include_router(github_router(sessions, oauth, files, api, settings, github))
    app.include_router(analysis_router(api, analysis, settings))

    @app.exception_handler(ApiError)
    def api_error(request: Request, error: ApiError) -> Response:
        """Answer an error a component raised, as JSON."""
        if not request.url.path.startswith("/api/"):
            return error_answer(request, error.status)  # a page the browser navigated to: the site's own error page
        body = {"error": {"code": error.code, "message": error.message}}
        return JSONResponse(body, status_code=error.status)

    def error_answer(request: Request, status: int) -> Response:
        """Answer an error with no technical detail: JSON for the API, a static page for the rest."""
        if request.url.path.startswith("/api/"):
            code, message = API_ERRORS.get(status, API_ERRORS[500])
            return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)
        page = "404.html" if status == 404 else "error.html"
        return FileResponse(STATIC / page, status_code=status, media_type="text/html; charset=utf-8")

    @app.exception_handler(StarletteHTTPException)
    def http_error(request: Request, error: StarletteHTTPException) -> Response:
        """Answer 404, 405 and the rest with the site's own answers."""
        return error_answer(request, error.status_code)

    @app.exception_handler(RequestValidationError)
    def invalid_request(request: Request, error: RequestValidationError) -> Response:
        """Answer 400 (not 422) for a request whose parameters are not valid."""
        return error_answer(request, 400)

    @app.exception_handler(Exception)
    def unexpected(request: Request, error: Exception) -> Response:
        """Log a bug and answer without the traceback."""
        log.error("unhandled error", exc_info=error, extra={"path": request.url.path})
        return error_answer(request, 500)

    return app
