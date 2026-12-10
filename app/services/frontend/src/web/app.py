"""create_app: builds the FastAPI application and wires the controllers to the pieces they use.

Layer 3 (wiring): no logic of its own beyond the error answers and the shared objects. The pages are static HTML; the
browser's JavaScript talks to the JSON API under ``/api``.
"""

import logging
from collections.abc import Iterator
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, Response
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
from web.components.inputs import shorten
from web.components.problem import problem_response
from web.components.stats_format import views
from web.components.stats_hub import StatsHub
from web.controllers.analysis import analysis_router
from web.controllers.github import github_router
from web.controllers.health import health_router
from web.controllers.indexing import indexing_router
from web.controllers.pages import pages_router
from web.controllers.search import search_router
from web.controllers.security import add_security, add_security_headers
from web.controllers.stats import stats_router
from web.types.ai_settings import AiSettings
from web.types.api_error import ApiError
from web.types.github_settings import GithubSettings
from web.types.settings import Settings
from web.types.stats_view import StatsView

log = logging.getLogger(__name__)

#: The static files (HTML pages, CSS, JavaScript), next to this module.
STATIC = Path(__file__).parent / "static"

#: The kind and the detail of the error answers the framework raises (not a component), by status. Other statuses use
#: 500's. ``%s`` is filled with the path (404) or the HTTP method (405).
API_ERRORS = {
    400: ("invalid_request", "O pedido tem dados que o site não aceita. Verifique o que enviou e tente outra vez."),
    404: ("not_found", 'O endereço "%s" não existe. Confira o endereço da API.'),
    405: (
        "method_not_allowed",
        "O método %s não é permitido neste endereço. Use o método indicado na documentação do site.",
    ),
    500: (
        "server_error",
        "Erro interno do servidor. Tente outra vez daqui a pouco; se continuar, avise o administrador.",
    ),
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
    add_security(app, settings.max_body_bytes)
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
        """Answer an error a component raised, as a problem (RFC 9457)."""
        if not request.url.path.startswith("/api/"):
            return error_answer(request, error.status)  # a page the browser navigated to: the site's own error page
        headers = {**retry_headers(error.status), **error.headers}
        return problem_response(error.status, error.code, error.message, request.url.path, headers)

    def retry_headers(status: int) -> dict[str, str]:
        """Return ``Retry-After`` for a 503 (RFC 9110): the longest pause between two rounds on the Gateways."""
        if status == 503:
            return {"Retry-After": str(max(1, round(settings.gateway_pause_max)))}
        return {}

    def error_answer(
        request: Request,
        status: int,
        code: str | None = None,
        message: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> Response:
        """Answer an error with no technical detail: a problem for the API, a static page for the rest."""
        if request.url.path.startswith("/api/"):
            default_code, default_message = API_ERRORS.get(status, API_ERRORS[500])
            if code is None:
                code = default_code
            if message is None:
                message = default_message
                if status == 404:
                    message = message % shorten(request.url.path)
                if status == 405:
                    message = message % shorten(request.method)
            return problem_response(status, code, message, request.url.path, headers)
        page = "404.html" if status == 404 else "error.html"
        return FileResponse(STATIC / page, status_code=status, media_type="text/html; charset=utf-8")

    @app.exception_handler(StarletteHTTPException)
    def http_error(request: Request, error: StarletteHTTPException) -> Response:
        """Answer 404, 405 and the rest with the site's own answers (a 405 keeps its ``Allow`` header, RFC 9110)."""
        return error_answer(request, error.status_code, headers=dict(error.headers or {}))

    @app.exception_handler(RequestValidationError)
    def invalid_request(request: Request, error: RequestValidationError) -> Response:
        """Answer 400 (not 422) for a request whose parameters are not valid, naming the first one that is wrong."""
        content_type = request.headers.get("content-type", "")
        if request.method in ("POST", "PUT", "PATCH") and not content_type.startswith("application/json"):
            return error_answer(
                request,
                415,
                "unsupported_media_type",
                "Este endereço só aceita pedidos com o tipo application/json.",
            )
        message = None
        problems = error.errors()
        if len(problems) > 0:
            field = shorten(str(problems[0]["loc"][-1]))
            message = 'O campo "%s" do pedido falta ou não é válido. Corrija-o e tente outra vez.' % field
        return error_answer(request, 400, None, message)

    @app.exception_handler(Exception)
    def unexpected(request: Request, error: Exception) -> Response:
        """Log a bug and answer without the traceback."""
        log.error("unhandled error", exc_info=error, extra={"path": request.url.path})
        response = error_answer(request, 500)
        add_security_headers(request, response)  # this handler runs outside the middleware
        return response

    return app
