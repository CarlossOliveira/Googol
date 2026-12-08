"""Analysis controller: ``GET /api/analysis`` gives a text written by an AI about the results of a search.

Layer 3 (controller). It is a separate call from the search, so the results never wait for the AI.
"""

from fastapi import APIRouter

from web.components.ai_analysis import AiAnalysis
from web.components.gateway_api import GatewayApi
from web.components.inputs import clean_page, clean_query
from web.types.settings import Settings


def analysis_router(api: GatewayApi, analysis: AiAnalysis, settings: Settings) -> APIRouter:
    """Build the router of the analysis API.

    Args:
        api (GatewayApi): Where the results come from (the server searches again: the browser cannot choose the
            text the AI reads).
        analysis (AiAnalysis): Writes the text.
        settings (Settings): The limits of a query and of a page number.
    """
    router = APIRouter()

    @router.api_route("/api/analysis", methods=["GET", "HEAD"])
    def analyse(q: str = "", page: str = "0") -> dict[str, str | bool]:
        """Analyse a page of results.

        ``enabled`` is false when the analysis is off (a normal answer, so the browser console stays clean), and
        ``empty`` is true when there is nothing to analyse; ``text`` is empty in both cases.
        """
        query = clean_query(q, settings.max_query_length)
        number = clean_page(page, settings.max_page)
        if not analysis.settings.enabled:
            return {"query": query, "text": "", "empty": True, "enabled": False}
        results = api.search(query, number, settings.page_size)["results"]
        if not results:
            return {"query": query, "text": "", "empty": True, "enabled": True}
        return {"query": query, "text": analysis.analyse(query, results), "empty": False, "enabled": True}

    return router
