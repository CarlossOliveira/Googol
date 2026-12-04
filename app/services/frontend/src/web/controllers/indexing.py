"""Indexing controller: ``POST /api/index`` asks the Gateways to index a URL (the crawler then follows its links).

Layer 3 (controller).
"""

from fastapi import APIRouter
from pydantic import BaseModel

from web.components.gateway_api import GatewayApi
from web.components.inputs import clean_url


class IndexRequest(BaseModel):
    """The body of ``POST /api/index``."""

    url: str


def indexing_router(api: GatewayApi, max_url_length: int) -> APIRouter:
    """Build the router of the indexing API.

    Args:
        api (GatewayApi): Where the URL goes.
        max_url_length (int): Longest URL accepted.
    """
    router = APIRouter()

    @router.post("/api/index", status_code=202)
    def index(request: IndexRequest) -> dict[str, str]:
        """Queue a URL: 202 with the URL as the server understood it; 400, 409, 429, 503 or 504 as an error."""
        url = clean_url(request.url, max_url_length)
        api.index_url(url)
        return {"status": "queued", "url": url}

    return router
