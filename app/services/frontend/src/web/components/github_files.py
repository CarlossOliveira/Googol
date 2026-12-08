"""GithubFiles: finds files on GitHub that contain the search terms, through its REST API (``/search/code``).

Layer 2 (component). It returns the addresses of the files' pages on GitHub, which are HTML, so the Downloader can
index them.
"""

import json
import logging
import re

from services.common.url.is_safe_url import is_safe_url
from web.common.rest.rest_client import RestClient
from web.common.rest.rest_error import RestError
from web.types.api_error import LOGIN_CHALLENGE, ApiError
from web.types.github_settings import GithubSettings

log = logging.getLogger(__name__)

#: What follows the GitHub site in the address of a file's page: owner, repository, ``blob``, commit or branch, and path.
BLOB = re.compile(r"^[^/]+/[^/]+/blob/[^/]+/.+$")


class GithubFiles:
    """Searches the code on GitHub for the terms of a search."""

    def __init__(self, rest: RestClient, settings: GithubSettings) -> None:
        """Use rest to call the GitHub API at the addresses in settings."""
        self.rest = rest
        self.settings = settings

    def page_url(self, html_url: object) -> str | None:
        """Return the address of a file's page on GitHub, or None if ``html_url`` is not one (another site, a folder...)."""
        prefix = self.settings.web_url + "/"
        if not isinstance(html_url, str) or not html_url.startswith(prefix):
            return None
        if BLOB.match(html_url[len(prefix) :]) is None:
            return None
        return html_url

    def search(self, token: str, terms: str) -> list[str]:
        """Return the addresses of the pages of up to ``files`` files that contain the terms.

        Args:
            token (str): The user's OAuth access token (it goes in the ``Authorization`` header only).
            terms (str): The search terms.

        Raises:
            ApiError: 401 ``github_login_required`` (token refused or revoked), 429 ``github_rate_limited``,
                400 ``github_bad_query``, 502 ``github_unavailable`` (no answer, a server error, a bad answer).
        """
        headers = {
            "Authorization": "Bearer " + token,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": self.settings.api_version,
        }
        params = {"q": terms, "per_page": str(min(100, self.settings.files * 4))}
        try:
            answer = self.rest.request("GET", self.settings.api_url + "/search/code", headers=headers, params=params)
        except RestError as error:
            log.warning("github unreachable", extra={"error": str(error)})
            raise ApiError(
                502,
                "github_unavailable",
                "O GitHub não respondeu (sem ligação ou demorou demasiado). Tente outra vez daqui a pouco.",
            ) from error
        if answer.status == 401:
            raise ApiError(
                401,
                "github_login_required",
                "A sessão do GitHub terminou ou foi recusada. Clique outra vez no botão para iniciar sessão no GitHub.",
                LOGIN_CHALLENGE,
            )
        if answer.status == 429 or (answer.status == 403 and answer.headers.get("x-ratelimit-remaining") == "0"):
            raise ApiError(
                429,
                "github_rate_limited",
                "O GitHub recusou o pedido por excesso de pedidos. Espere um minuto e tente outra vez.",
            )
        if answer.status == 422:
            raise ApiError(
                400,
                "github_bad_query",
                "O GitHub não aceitou estes termos de pesquisa. Experimente palavras mais simples, sem caracteres especiais.",
            )
        if answer.status != 200:
            log.warning("github answered an error", extra={"status": answer.status})
            raise ApiError(502, "github_unavailable", "O GitHub respondeu com um erro. Tente outra vez daqui a pouco.")
        return self.pick(answer.text)

    def pick(self, text: str) -> list[str]:
        """Return the first ``files`` safe page addresses of a search answer (items that are not files are skipped)."""
        try:
            data = json.loads(text)
        except ValueError as error:
            raise ApiError(
                502,
                "github_unavailable",
                "O GitHub enviou uma resposta que o site não consegue ler. Tente outra vez daqui a pouco.",
            ) from error
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise ApiError(
                502,
                "github_unavailable",
                "O GitHub enviou uma resposta que o site não consegue ler. Tente outra vez daqui a pouco.",
            )
        urls: list[str] = []
        for item in items:
            page = self.page_url(item.get("html_url")) if isinstance(item, dict) else None
            if page is not None and is_safe_url(page) and page not in urls:
                urls.append(page)
            if len(urls) == self.settings.files:
                break
        return urls
