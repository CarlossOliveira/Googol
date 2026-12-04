"""Search controller: ``GET /api/search`` and ``GET /api/inlinks``.

Layer 3 (controller).
"""

from fastapi import APIRouter

from web.components.gateway_api import GatewayApi
from web.components.inputs import clean_page, clean_query, clean_url
from web.types.search_page import SearchPage
from web.types.settings import Settings


def search_router(api: GatewayApi, settings: Settings) -> APIRouter:
    """Build the router of the search API.

    Args:
        api (GatewayApi): Where the searches go.
        settings (Settings): The limits of a query, of a page number and of a URL, and the page size.
    """
    router = APIRouter()

    @router.get("/api/search")
    def search(q: str = "", page: str = "0") -> SearchPage:
        """Search: one page of results, best first (400 for a bad query or page; 503 and 504 as the Gateways say)."""
        query = clean_query(q, settings.max_query_length)
        number = clean_page(page, settings.max_page)
        return api.search(query, number, settings.page_size)

    @router.get("/api/inlinks")
    def inlinks(url: str = "") -> dict[str, str | list[str]]:
        """List the known pages that link to a URL (400 if the URL is not a plain http(s) one)."""
        clean = clean_url(url, settings.max_url_length)
        return {"url": clean, "urls": api.inlinks(clean)}

    return router
