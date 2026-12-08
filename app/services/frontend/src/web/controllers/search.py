"""Search controller: ``GET /api/search`` and ``GET /api/inlinks``.

Layer 3 (controller).
"""

from fastapi import APIRouter, Response

from web.components.problem import page_links
from web.components.gateway_api import GatewayApi
from web.components.inputs import clean_page, clean_query, clean_url
from web.types.search_page import SearchResults
from web.types.settings import Settings


def search_router(api: GatewayApi, settings: Settings) -> APIRouter:
    """Build the router of the search API.

    Args:
        api (GatewayApi): Where the searches go.
        settings (Settings): The limits of a query, of a page number and of a URL, and the page size.
    """
    router = APIRouter()

    @router.api_route("/api/search", methods=["GET", "HEAD"])
    def search(response: Response, q: str = "", page: str = "0") -> SearchResults:
        """Search: one page of results, best first; ``Link`` has the previous and next pages (400 for a bad query or page)."""
        query = clean_query(q, settings.max_query_length)
        number = clean_page(page, settings.max_page)
        found = api.search(query, number, settings.page_size)
        links = page_links("/api/search", {"q": query}, number, found["has_previous"], found["has_next"])
        if links != "":
            response.headers["Link"] = links
        return {
            "query": found["query"],
            "page": found["page"],
            "page_size": found["page_size"],
            "results": found["results"],
        }

    @router.api_route("/api/inlinks", methods=["GET", "HEAD"])
    def inlinks(url: str = "") -> dict[str, str | list[str]]:
        """List the known pages that link to a URL (400 if the URL is not a plain http(s) one)."""
        clean = clean_url(url, settings.max_url_length)
        return {"url": clean, "urls": api.inlinks(clean)}

    return router
