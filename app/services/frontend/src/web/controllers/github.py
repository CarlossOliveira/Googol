"""GitHub controller: sign in with OAuth 2.0 and index files of GitHub that contain the search terms.

Layer 3 (controller). The token stays in the server's session: the browser only has an opaque ``HttpOnly`` cookie.
"""

import logging
import secrets

from fastapi import APIRouter, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from web.common.oauth.oauth_client import OAuthClient
from web.common.oauth.oauth_error import OAuthError
from web.common.session.session_store import SessionStore
from web.components.gateway_api import GatewayApi
from web.components.github_files import GithubFiles
from web.components.inputs import add_param, clean_next, clean_query
from web.types.api_error import LOGIN_CHALLENGE, ApiError
from web.types.github_settings import GithubSettings
from web.types.settings import Settings

log = logging.getLogger(__name__)

#: The session cookie.
COOKIE = "googol_session"

#: Codes of a Gateway failure that make it pointless to try the other files.
STOP_CODES = ("unavailable", "no_barrels", "timeout", "recovering", "queue_full")


class GithubIndexRequest(BaseModel):
    """The body of ``POST /api/github/index``."""

    q: str


def github_router(
    sessions: SessionStore,
    oauth: OAuthClient | None,
    files: GithubFiles,
    api: GatewayApi,
    settings: Settings,
    github: GithubSettings,
) -> APIRouter:
    """Build the router of the GitHub integration.

    Args:
        sessions (SessionStore): Where the state of the sign-in and the token are kept.
        oauth (OAuthClient | None): The OAuth 2.0 flow, or None when the integration is off.
        files (GithubFiles): The search of files.
        api (GatewayApi): Where the files' addresses are sent to be indexed.
        settings (Settings): The limits of a query.
        github (GithubSettings): The application's settings (``enabled``, the session lifetime comes from settings).
    """
    router = APIRouter()

    def session_of(request: Request) -> dict[str, str] | None:
        """Return the session of the browser, or None."""
        return sessions.get(request.cookies.get(COOKIE))

    def start_session(request: Request, response: Response) -> dict[str, str]:
        """Open a session and give its id to the browser in a cookie that scripts cannot read."""
        session_id = sessions.create()
        response.set_cookie(
            COOKIE,
            session_id,
            max_age=int(sessions.ttl),
            httponly=True,
            samesite="lax",
            secure=request.url.scheme == "https",
            path="/",
        )
        data = sessions.get(session_id)
        assert data is not None
        return data

    @router.get("/auth/github/login")
    def login(request: Request, next: str = "/search") -> Response:
        """Send the browser to GitHub to allow the access (step 1 of the authorization code flow)."""
        target = clean_next(next)
        if oauth is None:
            return RedirectResponse(add_param(target, "github", "disabled"), status_code=302)
        response = RedirectResponse("/", status_code=302)
        state = secrets.token_urlsafe(24)
        data = session_of(request)
        if data is None:
            data = start_session(request, response)
        data["oauth_state"] = state
        data["next"] = target
        response.headers["location"] = oauth.authorize_url(state)
        return response

    @router.get("/auth/github/callback")
    def callback(request: Request, code: str = "", state: str = "", error: str = "") -> Response:
        """Take the user coming back from GitHub (step 2): check the state, trade the code for a token."""
        data = session_of(request)
        expected = data.pop("oauth_state", "") if data is not None else ""
        if data is None or expected == "" or not secrets.compare_digest(expected.encode(), state.encode()):
            raise ApiError(
                400,
                "invalid_state",
                "O pedido de início de sessão do GitHub não é válido ou já expirou. Volte à pesquisa e clique outra vez em indexar ficheiros do GitHub.",
            )
        target = clean_next(data.pop("next", "/search"))
        if oauth is None or error != "" or code == "":
            return RedirectResponse(add_param(target, "github", "denied"), status_code=302)
        try:
            data["github_token"] = oauth.exchange_code(code)
        except OAuthError as problem:
            log.warning("github sign-in failed", extra={"error": str(problem)})
            return RedirectResponse(add_param(target, "github", "error"), status_code=302)
        return RedirectResponse(add_param(target, "github", "ready"), status_code=302)

    @router.get("/api/github/session")
    def session_state(request: Request) -> dict[str, bool]:
        """Tell whether the integration is on and whether this browser has signed in."""
        data = session_of(request)
        return {"enabled": github.enabled, "authenticated": data is not None and "github_token" in data}

    @router.post("/api/github/index")
    def index(request: Request, body: GithubIndexRequest) -> dict[str, object]:
        """Index up to ``GITHUB_FILES`` new files of GitHub that contain the terms (401 if the user must sign in)."""
        if not github.enabled:
            raise ApiError(
                503,
                "github_disabled",
                "A integração com o GitHub está desligada neste servidor (faltam as chaves GITHUB_* no googol.properties). Peça ao administrador para a configurar.",
            )
        data = session_of(request)
        if data is None or "github_token" not in data:
            raise ApiError(
                401,
                "github_login_required",
                "Para indexar ficheiros do GitHub tem de iniciar sessão no GitHub primeiro. Clique outra vez no botão para ser reencaminhado.",
                LOGIN_CHALLENGE,
            )
        query = clean_query(body.q, settings.max_query_length)
        try:
            urls = files.search(data["github_token"], query)
        except ApiError as error:
            if error.code == "github_login_required":
                data.pop("github_token", None)
            raise
        results: list[dict[str, str]] = []
        queued = 0
        for url in urls:
            if queued == files.settings.files:
                break
            try:
                api.index_url(url)
                results.append({"url": url, "status": "queued"})
                queued += 1
            except ApiError as error:
                if error.code in STOP_CODES:
                    raise
                status = "already_known" if error.code == "already_known" else "failed"
                results.append({"url": url, "status": status})
        counts = {"queued": 0, "already_known": 0, "failed": 0}
        for result in results:
            counts[result["status"]] += 1
        return {"query": query, "files": results, **counts}

    return router
